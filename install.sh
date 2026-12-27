#!/usr/bin/env bash
set -euo pipefail
umask 077
REPO='vort1xxx/Vortix-Grades'
REF='main'
DOMAIN=''
IP=''
EMAIL=''
PROXY=0
DRY=0
RESTORE=''
PORT=8765
HTTPS_PORT=443
HTTPS_PORT_SET=0
BASE=/opt/vortix-grades
DATA=/var/lib/vortix-grades
CFG=/etc/vortix-grades
while (($#)); do
 case "$1" in
  --domain) DOMAIN="${2:?Укажи домен}";shift 2;;
  --ip) IP="${2:?Укажи IP}";shift 2;;
  --email) EMAIL="${2:?Укажи email}";shift 2;;
  --ref) REF="${2:?Укажи версию}";shift 2;;
  --restore) RESTORE="${2:?Укажи путь к SQLite}";shift 2;;
  --https-port) HTTPS_PORT="${2:?Укажи HTTPS-порт}";HTTPS_PORT_SET=1;shift 2;;
  --proxy-only) PROXY=1;shift;;
  --dry-run) DRY=1;shift;;
  *) echo "Неизвестный параметр: $1" >&2;exit 1;;
 esac
done
if [[ -z "$DOMAIN" ]];then
 read -r -p 'Домен журнала (например, example.org): ' DOMAIN </dev/tty
fi
DOMAIN="${DOMAIN,,}"
[[ "$DOMAIN" =~ ^([a-z0-9]([a-z0-9-]{0,61}[a-z0-9])?\.)+[a-z0-9]([a-z0-9-]{0,61}[a-z0-9])?$ && ${#DOMAIN} -le 253 ]] || { echo 'Некорректный домен';exit 1; }
[[ "$REF" =~ ^[a-zA-Z0-9._-]+$ && "$REF" != "." && "$REF" != ".." ]] || { echo 'Некорректная версия';exit 1; }
if [[ -z "$IP" ]];then
 read -r -p 'Публичный IPv4 сервера: ' IP </dev/tty
fi
[[ "$IP" =~ ^[0-9]{1,3}(\.[0-9]{1,3}){3}$ ]] || { echo 'Некорректный IPv4';exit 1; }
[[ -z "$EMAIL" || "$EMAIL" =~ ^[a-zA-Z0-9._%+-]+@[a-zA-Z0-9.-]+\.[a-zA-Z]{2,}$ ]] || { echo 'Некорректный email';exit 1; }
if ((!HTTPS_PORT_SET)) && [[ -f "$CFG/https-port" ]];then HTTPS_PORT="$(cat "$CFG/https-port")";fi
[[ "$HTTPS_PORT" =~ ^[1-9][0-9]{0,4}$ ]] && ((HTTPS_PORT==443 || HTTPS_PORT>=1024 && HTTPS_PORT<=65535 && HTTPS_PORT!=PORT)) || { echo 'HTTPS-порт: 443 или 1024–65535 (кроме 8765).';exit 1; }
ORIGIN="https://$DOMAIN"
if ((HTTPS_PORT!=443));then ORIGIN+=":$HTTPS_PORT";fi
render_caddyfile(){
 local tls_alpn='' hsts=''
 if ((HTTPS_PORT!=443));then tls_alpn='disable_tlsalpn_challenge';else hsts='header Strict-Transport-Security "max-age=31536000"';fi
 cat <<EOF
{
    admin off
    auto_https disable_redirects
}
http://$DOMAIN {
    redir $ORIGIN{uri} 308
}
$ORIGIN {
    tls {
        issuer acme https://acme-v02.api.letsencrypt.org/directory {
            ${EMAIL:+email $EMAIL}
            $tls_alpn
        }
    }
    reverse_proxy 127.0.0.1:$PORT
    $hsts
}
EOF
}
if ((DRY));then
 printf 'Проверка без изменений: %s → %s; приложение 127.0.0.1:%s; внешний прокси %s; версия %s; HTTPS %s\n' "$DOMAIN" "$IP" "$PORT" "$PROXY" "$REF" "$ORIGIN"
 if ((!PROXY));then render_caddyfile;fi
 exit 0
fi
[[ "$EUID" == 0 ]] || { echo 'Запусти установщик через sudo bash.';exit 1; }
[[ -f /etc/os-release ]] && . /etc/os-release
[[ "${ID:-}" == debian || "${ID:-}" == ubuntu ]] || { echo 'Поддерживаются Debian и Ubuntu.';exit 1; }
command -v systemctl >/dev/null && command -v ss >/dev/null && command -v flock >/dev/null || { echo 'Нужны systemd, ss (iproute2) и flock (util-linux).';exit 1; }
exec 9>/run/lock/vortix-grades.lock
flock -n 9 || { echo 'Установка или обновление уже выполняется.';exit 1; }
getent ahostsv4 "$DOMAIN" | awk '{print $1}' | grep -Fxq "$IP" || { echo "DNS $DOMAIN не указывает на $IP. Исправь A-запись.";exit 1; }
if [[ -f "$CFG/domain" && "$(cat "$CFG/domain")" != "$DOMAIN" ]];then
 echo 'Домен установленного журнала отличается. Новый домен не изменён.';exit 1
fi
if [[ -f "$CFG/mode" && "$(cat "$CFG/mode")" != "$PROXY" ]];then
 echo 'Режим прокси уже настроен. Не меняю его автоматически.';exit 1
fi
if ! systemctl is-active --quiet vortix-grades.service && [[ -n "$(ss -H -ltn 'sport = :8765')" ]];then
 echo 'Порт 8765 занят. Установка остановлена.';exit 1
fi
if ((!PROXY));then
 if systemctl is-active --quiet caddy.service || systemctl is-enabled --quiet caddy.service;then
  echo 'Существующий Caddy занят. Не меняю его; используй --proxy-only.';exit 1
 fi
 OLD_HTTPS_PORT=443
 if [[ -f "$CFG/https-port" ]];then OLD_HTTPS_PORT="$(cat "$CFG/https-port")";fi
 if ! systemctl is-active --quiet vortix-grades-caddy.service;then
  if [[ -n "$(ss -H -ltn "( sport = :80 or sport = :$HTTPS_PORT )")" ]];then
   echo "Порт 80 или $HTTPS_PORT уже занят. Ничего не меняю."
   echo 'Если 443 занят, выбери --https-port 8443 (80 должен быть свободен).';exit 1
  fi
 elif [[ "$OLD_HTTPS_PORT" != "$HTTPS_PORT" ]] && [[ -n "$(ss -H -ltn "sport = :$HTTPS_PORT")" ]];then
  echo "Новый HTTPS-порт $HTTPS_PORT уже занят. Ничего не меняю.";exit 1
 fi
fi
if [[ -n "$RESTORE" && ! -f "$RESTORE" ]];then echo 'Файл SQLite не найден';exit 1;fi
missing=()
for bin in curl tar python3; do command -v "$bin" >/dev/null || missing+=("$bin");done
if ((${#missing[@]}));then apt-get update;apt-get install -y "${missing[@]}";fi
tmp="$(mktemp -d)";trap 'rm -rf -- "$tmp"' EXIT
curl --proto '=https' --tlsv1.2 -fsSL "https://github.com/$REPO/archive/refs/heads/$REF.tar.gz" -o "$tmp/release.tgz" || curl --proto '=https' --tlsv1.2 -fsSL "https://github.com/$REPO/archive/refs/tags/$REF.tar.gz" -o "$tmp/release.tgz"
mkdir "$tmp/src";tar -xzf "$tmp/release.tgz" --strip-components=1 -C "$tmp/src"
[[ -s "$tmp/src/app.py" && -s "$tmp/src/VERSION" && -s "$tmp/src/web/editor.html" && -s "$tmp/src/update.sh" && -s "$tmp/src/grades" ]] || { echo 'Архив неполный';exit 1; }
python3 -m py_compile "$tmp/src/app.py"
bash -n "$tmp/src/update.sh"
bash -n "$tmp/src/grades"
if [[ -n "$RESTORE" ]];then python3 "$tmp/src/app.py" verify "$RESTORE";fi
if [[ ! -f "$CFG/auth.json" ]];then
 python3 "$tmp/src/app.py" passwd "$tmp/auth.json"
fi
if ((!PROXY)) && ! command -v caddy >/dev/null;then
 apt-get update
 # Prevent the package's default service from starting before our dedicated service is configured.
 if [[ -e /etc/systemd/system/caddy.service || -e /etc/caddy/Caddyfile ]];then echo 'Обнаружена конфигурация Caddy; не меняю её.';exit 1;fi
 systemctl mask caddy.service
 apt-get install -y caddy
fi
id vortixgrades >/dev/null 2>&1 || useradd --system --no-create-home --shell /usr/sbin/nologin vortixgrades
install -d -m 0755 "$BASE"
install -d -o vortixgrades -g vortixgrades -m 0700 "$DATA"
install -d -o root -g vortixgrades -m 0750 "$CFG"
install -m 0644 "$tmp/src/app.py" "$tmp/src/VERSION" "$BASE/"
install -m 0755 "$tmp/src/update.sh" "$BASE/update.sh"
install -m 0755 "$tmp/src/grades" "$BASE/grades"
if [[ ( -e /usr/local/bin/grades || -L /usr/local/bin/grades ) && ! /usr/local/bin/grades -ef "$BASE/grades" ]];then echo "Команда grades уже существует; доступна $BASE/grades";else ln -sfn "$BASE/grades" /usr/local/bin/grades;fi
install -d -m 0755 "$BASE/web";install -m 0644 "$tmp/src/web/"*.html "$tmp/src/web/"*.js "$BASE/web/"
printf '%s\n' "$DOMAIN" > "$CFG/domain"
printf '%s\n' "$PROXY" > "$CFG/mode"
if [[ ! -f "$CFG/auth.json" ]];then install -o root -g vortixgrades -m 0640 "$tmp/auth.json" "$CFG/auth.json";fi
if [[ ! -f "$DATA/grades.sqlite3" ]];then
 python3 "$BASE/app.py" init "$DATA/grades.sqlite3"
 chown vortixgrades:vortixgrades "$DATA/grades.sqlite3";chmod 600 "$DATA/grades.sqlite3"
fi
if [[ -n "$RESTORE" ]];then
 read -r -p 'Заменить текущую базу указанной копией? [y/N]: ' ans </dev/tty
 if [[ "$ans" =~ ^[yY]([eE][sS])?$ ]];then
  systemctl stop vortix-grades.service 2>/dev/null || true
  backup="$DATA/backup-$(date -u +%Y%m%dT%H%M%SZ).sqlite3"
  python3 "$BASE/app.py" backup "$DATA/grades.sqlite3" "$backup"
  python3 "$BASE/app.py" restore "$RESTORE" "$DATA/grades.sqlite3" || { systemctl start vortix-grades.service || true;exit 1; }
  chown vortixgrades:vortixgrades "$DATA/grades.sqlite3"
 fi
fi
python3 "$BASE/app.py" verify "$DATA/grades.sqlite3"
cat > /etc/systemd/system/vortix-grades.service <<EOF
[Unit]
Description=Vortix Grades
After=network.target
[Service]
User=vortixgrades
Group=vortixgrades
ExecStart=/usr/bin/python3 $BASE/app.py serve --db $DATA/grades.sqlite3 --auth $CFG/auth.json --origin $ORIGIN --port $PORT
Restart=on-failure
UMask=0077
NoNewPrivileges=true
PrivateTmp=true
ProtectHome=true
ProtectSystem=strict
ReadWritePaths=$DATA
[Install]
WantedBy=multi-user.target
EOF
if ((!PROXY));then
 getent passwd caddy >/dev/null || useradd --system --home-dir /var/lib/vortix-grades-caddy --shell /usr/sbin/nologin caddy
 install -d -m 0700 -o caddy -g caddy /var/lib/vortix-grades-caddy
 # Only write our own configuration, never the default Caddyfile.
 install -d -m 0755 /etc/vortix-grades-caddy
 render_caddyfile > /etc/vortix-grades-caddy/Caddyfile
 chmod 644 /etc/vortix-grades-caddy/Caddyfile
 caddy validate --config /etc/vortix-grades-caddy/Caddyfile --adapter caddyfile
 cat > /etc/systemd/system/vortix-grades-caddy.service <<'EOF'
[Unit]
Description=Vortix Grades HTTPS
After=network-online.target vortix-grades.service
Wants=network-online.target
[Service]
User=caddy
Group=caddy
Environment=XDG_DATA_HOME=/var/lib/vortix-grades-caddy
Environment=XDG_CONFIG_HOME=/var/lib/vortix-grades-caddy
ExecStart=/usr/bin/caddy run --config /etc/vortix-grades-caddy/Caddyfile --adapter caddyfile
AmbientCapabilities=CAP_NET_BIND_SERVICE
CapabilityBoundingSet=CAP_NET_BIND_SERVICE
NoNewPrivileges=true
PrivateTmp=true
ProtectHome=true
ProtectSystem=strict
ReadWritePaths=/var/lib/vortix-grades-caddy
Restart=on-failure
[Install]
WantedBy=multi-user.target
EOF
fi
AUTO_NEW=0
[[ -f /etc/systemd/system/vortix-grades-update.timer ]] || AUTO_NEW=1
cat > /etc/systemd/system/vortix-grades-update.service <<EOF
[Unit]
Description=Vortix Grades automatic update
After=network-online.target
Wants=network-online.target
[Service]
Type=oneshot
ExecStart=$BASE/update.sh
EOF
cat > /etc/systemd/system/vortix-grades-update.timer <<'EOF'
[Unit]
Description=Check Vortix Grades release daily
[Timer]
OnCalendar=daily
RandomizedDelaySec=3600
Persistent=true
[Install]
WantedBy=timers.target
EOF
systemctl daemon-reload
systemctl enable vortix-grades.service
systemctl restart vortix-grades.service
for i in {1..20};do curl -fsS --max-time 2 http://127.0.0.1:$PORT/health >/dev/null && break;sleep 1;done
curl -fsS --max-time 2 http://127.0.0.1:$PORT/health >/dev/null || { journalctl -u vortix-grades -n 20 --no-pager;exit 1; }
if ((!PROXY));then
 systemctl enable vortix-grades-caddy.service
 systemctl restart vortix-grades-caddy.service
 printf '%s\n' "$HTTPS_PORT" > "$CFG/https-port"
 echo "Caddy автоматически получает и продлевает сертификат Let's Encrypt. Порты 80/$HTTPS_PORT должны быть доступны извне."
else
 printf '%s\n' "$HTTPS_PORT" > "$CFG/https-port"
 echo 'Настрой действующий HTTPS-прокси на http://127.0.0.1:8765. Установщик не трогает его сертификаты.'
fi
if ((AUTO_NEW));then systemctl enable --now vortix-grades-update.timer;fi
echo "Просмотр: $ORIGIN/view"
echo "Редактор: $ORIGIN/editor"
echo 'Состояние HTTPS проверяй: sudo journalctl -u vortix-grades-caddy -n 30'
