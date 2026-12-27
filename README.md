# Vortix Grades

Журнал оценок: ученики и работы в виде таблицы. Группа видит оценки, редактор доступен только по паролю. Тема соответствует настройкам устройства.

## Установка на Debian / Ubuntu

На VPS с доступом в Интернет:

```bash
curl -fsSL https://raw.githubusercontent.com/vort1xxx/Vortix-Grades/main/install.sh | sudo bash -s -- --domain example.org --ip 192.0.2.1
```

Замени пример на свой домен и публичный IPv4. Если не передать параметры, установщик спросит их. DNS должен указывать на VPS. Введи и подтверди пароль редактора. Приложение использует SQLite, запускается через systemd, а Caddy автоматически получает и продлевает бесплатный HTTPS-сертификат Let's Encrypt. Доступность из конкретной сети зависит от провайдера и DNS.

- Просмотр: `https://ДОМЕН/view`
- Редактор: `https://ДОМЕН/editor`

Если 443 уже занят, журнал можно установить на 8443, не останавливая другие службы:

```bash
curl -fsSL https://raw.githubusercontent.com/vort1xxx/Vortix-Grades/main/install.sh | sudo bash -s -- --domain example.org --ip 192.0.2.1 --https-port 8443
```

Просмотр: `https://example.org:8443/view`, редактор: `https://example.org:8443/editor`. Для сертификата используется HTTP-01 через свободный порт 80, TLS-ALPN-01 отключён. Caddy продлевает сертификат автоматически. Открой 80 и 8443 извне; порт 443 и другие службы не меняются.

**Важно:** любой, у кого есть ссылка, увидит ФИО и оценки; поисковая индексация отключена, но это не ограничение доступа.

Установщик проверяет DNS и занятые порты; не переписывает настройки существующего прокси и не меняет firewall. Для обычной установки открой 80/443; с альтернативным HTTPS-портом — 80 и выбранный порт. При занятом веб-сервере запусти установщик с `--proxy-only`: он поднимет приложение на 127.0.0.1:8765, а HTTPS нужно настроить в существующем прокси. Проверить сертификат после установки: `sudo journalctl -u vortix-grades-caddy -n 30`.

## Перенос базы

Скопируй отдельно полученный файл `grades.sqlite3` на VPS с помощью SCP/SFTP. Например, в домашний каталог. Выполни `sudo grades restore /полный/путь/grades.sqlite3` и подтверди замену базы. Журнал проверит SQLite и сохранит предыдущую копию. При первой установке можно передать установщику `--restore /полный/путь/grades.sqlite3`. Пароль редактора сохраняется. Реальные ФИО и оценки никогда не входят в репозиторий.

## Обновление и резервная копия

Автообновление включено при первой установке. Раз в сутки проверяется последний стабильный релиз GitHub; перед обновлением создаётся резервная копия SQLite. При ошибке запуска возвращается предыдущий код. База, пароль, домен, порт и настройки прокси сохраняются.

```bash
sudo grades status
sudo grades update
sudo grades restart
sudo grades logs
sudo grades backup
sudo grades restore /путь/к/grades.sqlite3
sudo grades auto-update on
sudo grades auto-update off
sudo grades auto-update status
```

Обновление новых системных настроек — повтори команду установки (те же домен и режим прокси).

```bash
sudo python3 /opt/vortix-grades/app.py backup /var/lib/vortix-grades/grades.sqlite3 /root/grades-backup.sqlite3
```

Смена пароля:

```bash
sudo python3 /opt/vortix-grades/app.py passwd /etc/vortix-grades/auth.json
sudo chown root:vortixgrades /etc/vortix-grades/auth.json
sudo systemctl restart vortix-grades
```

Запуск без установки: `bash install.sh --domain example.org --ip 192.0.2.1 --dry-run`.

## Проверка

```bash
python3 -m unittest discover -s tests -v
bash -n install.sh
```
