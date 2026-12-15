# Локальная работа с афишей

Рабочая копия: `D:\Projects\afisha-kurgan`.

## Забрать данные с VPS

```powershell
python tools\sync_working_copy.py pull
```

Скрипт копирует в проект:

- `app/data/events.json`, `venues.json`, `data.js`;
- черновики, корзину, источники, площадки и пользователей админки в `tools/out/`;
- загруженные файлы в `app/uploads/`.

Перед перезаписью локальные JSON сохраняются в `tools/out/_server_pull_backup/`.

## Запустить локальную работу

```cmd
tools\admin.cmd
tools\local-site.cmd
```

- админка: <http://127.0.0.1:8790/admin/>
- предпросмотр сайта: <http://127.0.0.1:8080/>

`admin.cmd` запускает админку с `AFISHA_DEPLOY_LOCAL=1`: публикация и правки
пересобирают `app/data/data.js` на компьютере, но не отправляют ничего на VPS.

## Что сейчас на VPS

Задачи автоматики, которые меняют данные, на VPS остановлены на время локальной работы:
VK, концерты, агрегаторы, дедупликация, source-agent и кино-таймер. Публичный
сайт остаётся доступен со старой сборкой. Резервная копия сервера лежит в
`/root/afisha-backups/pre-local-*.tgz`, резервная копия cron —
`/etc/cron.d/afisha-automation.before-local-*`.

## Финальная выкладка

Когда локальная версия готова:

```powershell
# 1. Данные админки, публичные JSON и uploads
python tools\sync_working_copy.py push

# 2. Если менялся код/шаблоны — быстрая выкладка без повторной загрузки media
python tools\deploy\publish.py --host 85.198.101.95 --domain afisha-kurgan.ru --fast

# 3. Вернуть серверную автоматику
python tools\sync_working_copy.py resume
```

`--fast` загружает только код, шаблоны и данные; `media/` на сервере сохраняется.
Если менялись картинки в `app/media/`, запускайте `publish.py` без `--fast`.
