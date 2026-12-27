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
if ((DRY));then
 printf 'Проверка без изменений: %s → %s; приложение 127.0.0.1:%s; внешний прокси %s; версия %s\n' "$DOMAIN" "$IP" "$PORT" "$PROXY" "$REF"
 exit 0
fi
[[ "$EUID" == 0 ]] || { echo 'Запусти установщик через sudo bash.';exit 1; }
[[ -f /etc/os-release ]] && . /etc/os-release
[[ "${ID:-}" == debian || "${ID:-}" == ubuntu ]] || { echo 'Поддерживаются Debian и Ubuntu.';exit 1; }
command -v systemctl >/dev/null && command -v ss >/dev/null || { echo 'Нужны systemd и ss (iproute2).';exit 1; }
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
if ((!PROXY)) && ! systemctl is-active --quiet vortix-grades-caddy.service;then
 if [[ -n "$(ss -H -ltn '( sport = :80 or sport = :443 )')" ]] || systemctl is-active --quiet caddy.service || systemctl is-enabled --quiet caddy.service;then
  echo 'Порты 80/443 или существующий Caddy заняты. Ничего не меняю.'
  echo 'Используй --proxy-only и настрой действующий прокси на 127.0.0.1:8765.';exit 1
 fi
fi
if [[ -n "$RESTORE" && ! -f "$RESTORE" ]];then echo 'Файл SQLite не найден';exit 1;fi
missing=()
for bin in curl tar python3; do command -v "$bin" >/dev/null || missing+=("$bin");done
if ((${#missing[@]}));then apt-get update;apt-get install -y "${missing[@]}";fi
tmp="$(mktemp -d)";trap 'rm -rf -- "$tmp"' EXIT
curl --proto '=https' --tlsv1.2 -fsSL "https://github.com/$REPO/archive/refs/heads/$REF.tar.gz" -o "$tmp/release.tgz" || curl --proto '=https' --tlsv1.2 -fsSL "https://github.com/$REPO/archive/refs/tags/$REF.tar.gz" -o "$tmp/release.tgz"
mkdir "$tmp/src";tar -xzf "$tmp/release.tgz" --strip-components=1 -C "$tmp/src"
[[ -s "$tmp/src/app.py" && -s "$tmp/src/VERSION" && -s "$tmp/src/web/editor.html" ]] || { echo 'Архив неполный';exit 1; }
python3 -m py_compile "$tmp/src/app.py"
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
ExecStart=/usr/bin/python3 $BASE/app.py serve --db $DATA/grades.sqlite3 --auth $CFG/auth.json --origin https://$DOMAIN --port $PORT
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
 cat > /etc/vortix-grades-caddy/Caddyfile <<EOF
{
    admin off
}
$DOMAIN {
    tls {
        issuer acme {
            ca https://acme-v02.api.letsencrypt.org/directory
            ${EMAIL:+email $EMAIL}
        }
    }
    reverse_proxy 127.0.0.1:$PORT
    header Strict-Transport-Security "max-age=31536000"
}
EOF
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
systemctl daemon-reload
systemctl enable vortix-grades.service
systemctl restart vortix-grades.service
for i in {1..20};do curl -fsS --max-time 2 http://127.0.0.1:$PORT/health >/dev/null && break;sleep 1;done
curl -fsS --max-time 2 http://127.0.0.1:$PORT/health >/dev/null || { journalctl -u vortix-grades -n 20 --no-pager;exit 1; }
if ((!PROXY));then
 systemctl enable vortix-grades-caddy.service
 systemctl restart vortix-grades-caddy.service
 echo "Caddy автоматически получает и продлевает сертификат Let's Encrypt. Порты 80/443 должны быть доступны извне."
else
 echo 'Настрой действующий HTTPS-прокси на http://127.0.0.1:8765. Установщик не трогает его сертификаты.'
fi
echo "Просмотр: https://$DOMAIN/view"
echo "Редактор: https://$DOMAIN/editor"
echo 'Состояние HTTPS проверяй: sudo journalctl -u vortix-grades-caddy -n 30'
