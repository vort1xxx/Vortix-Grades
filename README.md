# Vortix Grades

Журнал оценок: ученики и работы в виде таблицы. Группа видит оценки, редактор доступен только по паролю. Тема соответствует настройкам устройства.

## Установка на Debian / Ubuntu

На VPS с доступом в Интернет и свободными портами 80/443:

```bash
curl -fsSL https://raw.githubusercontent.com/vort1xxx/Vortix-Grades/main/install.sh | sudo bash -s -- --domain example.org --ip 192.0.2.1
```

Замени пример на свой домен и публичный IPv4. Если не передать параметры, установщик спросит их. DNS должен указывать на VPS. Введи и подтверди пароль редактора. Приложение использует SQLite, запускается через systemd, а Caddy автоматически получает и продлевает бесплатный HTTPS-сертификат Let's Encrypt. Доступность из конкретной сети зависит от провайдера и DNS.

- Просмотр: `https://ДОМЕН/view`
- Редактор: `https://ДОМЕН/editor`

**Важно:** любой, у кого есть ссылка, увидит ФИО и оценки; поисковая индексация отключена, но это не ограничение доступа.

Установщик проверяет DNS и занятые порты; не переписывает настройки существующего прокси и не меняет firewall. Открой 80/443 на VPS штатными средствами. При занятом веб-сервере запусти установщик с `--proxy-only`: он поднимет приложение на 127.0.0.1:8765, а HTTPS нужно настроить в существующем прокси. Проверить сертификат после установки: `sudo journalctl -u vortix-grades-caddy -n 30`.

## Перенос базы

Скопируй отдельно полученный файл `grades.sqlite3` на VPS с помощью SCP/SFTP. Например, в домашний каталог. Повтори команду установки, добавив параметр `--restore /полный/путь/grades.sqlite3` и подтверди замену базы. Установщик проверит SQLite и сохранит предыдущую копию. Реальные ФИО и оценки никогда не входят в репозиторий.

## Обновление и резервная копия

Повтори команду установки (те же домен и режим прокси). База и пароль сохраняются.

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
