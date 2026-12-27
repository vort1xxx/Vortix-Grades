#!/usr/bin/env bash
# Update only the application from its official stable GitHub release.
set -euo pipefail
umask 077
BASE=/opt/vortix-grades
DATA=/var/lib/vortix-grades
SERVICE=vortix-grades.service
REPO=vort1xxx/Vortix-Grades
[[ "$EUID" == 0 ]] || { echo 'Запусти через sudo.';exit 1; }
exec 9>/run/lock/vortix-grades.lock
flock -n 9 || { echo 'Установка или обновление уже выполняется.';exit 0; }
tmp="$(mktemp -d)"
changed=0
success=0
stopping=0
cleanup(){
 local result=$?
 trap - EXIT
 if ((changed && !success));then
  echo 'Обновление не прошло. Возвращаю прежний код.'
  systemctl stop "$SERVICE" || true
  install -m 0644 "$tmp/old/app.py" "$tmp/old/VERSION" "$BASE/"
  install -m 0755 "$tmp/old/update.sh" "$tmp/old/grades" "$BASE/"
  install -m 0644 "$tmp/old/web/"*.html "$tmp/old/web/"*.js "$BASE/web/"
  systemctl start "$SERVICE" || true
 elif ((stopping && !success));then
  systemctl start "$SERVICE" || true
 fi
 rm -rf -- "$tmp"
 exit "$result"
}
trap cleanup EXIT
current="$(cat "$BASE/VERSION")"
[[ "$current" =~ ^[0-9]+\.[0-9]+\.[0-9]+$ ]] || { echo 'Некорректная текущая версия.';exit 1; }
curl --proto '=https' --proto-redir '=https' --tlsv1.2 -fsSL --max-time 60 "https://api.github.com/repos/$REPO/releases/latest" -o "$tmp/latest.json"
tag="$(python3 - "$tmp/latest.json" "$current" <<'PY'
import json,re,sys
data=json.load(open(sys.argv[1]));tag=data.get("tag_name","")
if data.get("draft") is not False or data.get("prerelease") is not False or not re.fullmatch(r"v(?:0|[1-9]\d*)\.(?:0|[1-9]\d*)\.(?:0|[1-9]\d*)",tag):
    raise SystemExit("Нет подходящего стабильного релиза")
version=lambda s:tuple(map(int,s.split(".")))
if version(tag[1:])>version(sys.argv[2]):print(tag)
PY
)"
if [[ -z "$tag" ]];then echo "Актуальная версия $current.";exit 0;fi
echo "Обновление $current → ${tag#v}"
# Do not follow arbitrary release asset URLs supplied in JSON.
curl --proto '=https' --proto-redir '=https' --tlsv1.2 -fsSL --max-time 120 "https://github.com/$REPO/archive/refs/tags/$tag.tar.gz" -o "$tmp/source.tar.gz"
mkdir "$tmp/src"
# Extract exactly the expected release files. Reject links and unsafe archive paths.
python3 - "$tmp/source.tar.gz" "$tmp/src" <<'PY'
import sys,tarfile,pathlib
expected={"app.py","VERSION","install.sh","update.sh","grades","tests/test_app.py","tests/test_install.py","web/editor.html","web/editor.js","web/login.html","web/login.js","web/view.html","web/view.js"}
seen=set();out=pathlib.Path(sys.argv[2])
with tarfile.open(sys.argv[1],"r:gz") as archive:
    for m in archive:
        parts=m.name.split("/")
        if len(parts)<2:continue
        rel="/".join(parts[1:])
        if rel not in expected:continue
        if not m.isfile() or rel in seen or m.size>2_000_000:raise SystemExit("Недопустимый архив")
        seen.add(rel);target=out/rel;target.parent.mkdir(parents=True,exist_ok=True)
        target.write_bytes(archive.extractfile(m).read())
if seen!=expected:raise SystemExit("Неполный релиз")
PY
[[ "$(cat "$tmp/src/VERSION")" == "${tag#v}" ]] || { echo 'Версия архива не совпадает с тегом.';exit 1; }
bash -n "$tmp/src/update.sh"
bash -n "$tmp/src/grades"
(cd "$tmp/src" && PYTHONDONTWRITEBYTECODE=1 python3 -m unittest discover -s tests -q)
python3 "$tmp/src/app.py" verify "$DATA/grades.sqlite3"
install -d -m 0700 "$DATA/backups"
backup="$DATA/backups/grades-$current-$(date -u +%Y%m%dT%H%M%SZ).sqlite3"
# Stop only our journal. No changes to the proxy/Xray, firewall, or auth.
mkdir "$tmp/old";cp -a "$BASE/"{app.py,VERSION,update.sh,grades,web} "$tmp/old/"
stopping=1
systemctl stop "$SERVICE"
python3 "$BASE/app.py" backup "$DATA/grades.sqlite3" "$backup"
changed=1
install -m 0644 "$tmp/src/app.py" "$tmp/src/VERSION" "$BASE/"
install -m 0755 "$tmp/src/update.sh" "$tmp/src/grades" "$BASE/"
install -m 0644 "$tmp/src/web/"*.html "$tmp/src/web/"*.js "$BASE/web/"
systemctl start "$SERVICE"
for i in {1..20};do
 if curl -fsS --max-time 2 http://127.0.0.1:8765/health >/dev/null;then success=1;break;fi
 sleep 1
done
((success)) || { echo 'Новая версия не отвечает.';exit 1; }
echo "Обновлено: $(cat "$BASE/VERSION")"
