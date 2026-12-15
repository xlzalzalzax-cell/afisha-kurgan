# Инструменты проекта

Короткая карта файлов. Полная схема — в корневом [`CODE_MAP.md`](../CODE_MAP.md).

## Запуск

- `admin.cmd` — локальная админка: http://127.0.0.1:8790/admin/
- `serve.py` — локальная статика сайта
- `build_data.py` — собрать `app/data/data.js`
- `deploy/publish.py` — выложить сайт на сервер
- `check_project.py` — проверить, что файлы, API, задачи и конфиги на месте

## Сбор данных

- `aggregators_update.py` — HTML-афиши и агрегаторы (группа `events-html`)
- `parse_kassir.py` — Kassir.ru
- `parse_qt.mjs` — QuickTickets
- `parse_afisha.py` — сайты учреждений КТКО
- `concerts_refresh.py` — сверка и обновление концертных источников
- `parse_proschools.py` — резервный сбор сеансов Гулливера с ProSchools
- `quicktickets-manual.cmd` — ручная проверка QuickTickets с компьютера (без задачи Windows)
- `apply-server-changes.cmd` — пересобрать публичную афишу на сервере после проверки
- `event_rules.py` — общие правила сравнения событий и поиска дублей
- `dedupe_admin.py` — проверка и удаление дублей в админке (`--apply`)
- `cinema_update.py` — кинотеатры
- `vk_parse.mjs` → `vk_events_parse.mjs` → `vk_ocr.py` → `vk_to_drafts.py` → `vk_import_server.py` — ВК: стена, встречи из «Афиши», OCR, черновики

## Правила и конфиги

- `source_groups.json` — группы правил источников
- `vk_sources.json` — сообщества ВК
- `title_overrides.json` — ручные названия
- `genre_overrides.json` — ручные жанры

## Админка и API

- `admin_server.py` — API админки и кабинета
- `analytics_server.py` — аналитика
- `source_check_agent.py` — очередь проверок источников

## Обслуживание

- `monitor.py` — мониторинг
- `digest.py` — дайджест
- `push_reminders.py` — push-напоминания
- `venue_report.py`, `venue_report_pdf.py` — отчёты площадкам
- `analytics_report.py` — отчёт аналитики
- `uptimerobot.py` — UptimeRobot

## Обёртки и задачи

- `fix-tasks.cmd` — отключить локальные задачи (автоматизация теперь на сервере)
- `run-hidden.vbs` — запуск `.cmd` без окна (ручной/legacy-запуск)
- `run_automation.sh` — серверный запускатель задач
- `*-update.cmd`, `*-collect.cmd`, `*-report.cmd` — локальные обёртки для отладки
- список серверных задач и расписаний — в `CODE_MAP.md` и `docs/server-automation.md`

## Проверки

- `test_admin_api.py`, `test_store.mjs`, `test_webpush.py`, `test_dedupe.py`
- `e2e.mjs` — e2e-сценарии
- `check_project.py` — технический контроль проекта
