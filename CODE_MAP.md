# Карта кода «Афиша · Курган»

Этот файл — точка входа в проект. Он отвечает на вопросы «где лежит», «что за что отвечает» и «куда добавлять новое», чтобы новые функции не теряли старые.

## 1. Приложение (то, что видит пользователь)

| Файл | Ответственность |
|---|---|
| `app/index.html` | каркас одностраничного приложения |
| `app/js/store.js` | загрузка и фильтрация событий, даты, площадки, периоды, избранное |
| `app/js/app.js` | экраны, карточки, шторки событий/площадок, календарь, профиль, push, друзья |
| `app/js/map.js` | карта Leaflet, маркеры, маршруты |
| `app/css/app.css` | стили публичной части |
| `app/sw.js` | service worker и офлайн-кэш |
| `app/data/events.json`, `venues.json` | рабочие данные сайта |
| `app/data/data.js` | собранная копия данных для браузера |
| `app/media/events/` | локальные постеры событий |
| `app/vendor/` | Leaflet и сторонние библиотеки |
| `app/manifest.webmanifest` | PWA-манифест |

## 2. Админка

| Файл | Ответственность |
|---|---|
| `app/admin/index.html` | разметка админки: список, редактор, площадки, источники |
| `app/admin/admin.js` | вход, список событий, редактор, источники, проверка источников, массовые действия |
| `app/admin/admin.css` | стили админки |
| `tools/admin_server.py` | API и хранение админки: события, черновики, площадки, источники, пользователи, уведомления, публикация |

Админские данные на сервере: `/opt/afisha-admin/out/`. Публичные данные: `/var/www/afisha/data/`.

## 3. Кабинет площадки

| Файл | Ответственность |
|---|---|
| `app/org/index.html` | кабинет площадки |
| `app/org/org.js` | вход, заявки, свои события, статистика |
| `app/org/org.css` | стили кабинета |
| `tools/analytics_server.py` | API аналитики и кабинета |

## 4. Источники и группы правил

Главный принцип: **у ссылки нет собственного парсера правил**. У ссылки есть группа, а правила общие для всей группы.

Конфиг групп: `tools/source_groups.json`.

| Группа | Где правила | Кто собирает |
|---|---|---|
| `events-html` / «Афиши и агрегаторы» | `tools/source_groups.json` | `tools/aggregators_update.py` |
| `events-vk` / «ВКонтакте» | `tools/source_groups.json`, `tools/vk_to_drafts.py` | `vk_parse.mjs` → `vk_ocr.py` → `vk_to_drafts.py` → `vk_import_server.py` |
| `events-bars` / «Бары» | `tools/source_groups.json`, `tools/vk_to_drafts.py` | то же, что ВК; возраст по умолчанию 18+ |
| `events-tickets` / «Билетные сайты» | `tools/source_groups.json`, `tools/concerts_refresh.py` | `parse_kassir.py`, `parse_qt.mjs`, `concerts_refresh.py` |
| `events-ktko` / «Афиши учреждений» | `tools/source_groups.json`, `tools/parse_afisha.py` | `parse_afisha.py`, `concerts_refresh.py` |
| `events-cinema` / «Кинотеатры» | `tools/source_groups.json`, `tools/cinema_update.py` | `cinema_update.py` |

Сами ссылки хранятся в админке (`/api/sources`) и имеют поля `group_id`, `venue_id`, `active`, `note`. Новую ссылку добавляйте в нужную группу, а не пишите под неё отдельные правила.

## 5. Сборщики данных

| Файл | Что делает |
|---|---|
| `tools/aggregators_update.py` | общий HTML-сборщик событий для группы `events-html` |
| `tools/parse_kassir.py` | Kassir.ru → `tools/out/drafts-kassir.json` |
| `tools/parse_qt.mjs` | QuickTickets → `tools/out/drafts-qt.json` |
| `tools/parse_afisha.py` | сайты учреждений КТКО → `tools/out/drafts-ktko.json` |
| `tools/concerts_refresh.py` | обновление и сверка концертных источников, проверка страниц событий |
| `tools/parse_proschools.py` | резервный сбор сеансов Гулливера с ProSchools |
| `tools/cinema_update.py` | киносеансы: Ultra Cinema, «Россия», «Пушка», «Клумба» |
| `tools/vk_parse.mjs` | сбор постов ВК в `tools/out/vk/` |
| `tools/vk_events_parse.mjs` | сбор встреч из вкладки «Афиша» сообществ ВК |
| `tools/vk_ocr.py` | OCR постеров ВК |
| `tools/vk_to_drafts.py` | превращение постов ВК в черновики событий |
| `tools/vk_import_server.py` | импорт черновиков ВК в админку |
| `tools/event_rules.py` | общие правила дублей: площадка, дата/время, заголовок и текст описания |
| `tools/dedupe_events.py` | поиск дублей в локальном `app/data/events.json` |
| `tools/dedupe_admin.py` | ежедневная проверка дублей в опубликованных и черновиках через API |
| `tools/enrich_descriptions.py` | добор описаний |
| `tools/build_genres.py` | жанровые метки |
| `tools/build_data.py` | сборка `app/data/data.js` и проверка данных |

## 6. Обслуживание, публикация и мониторинг

| Файл | Что делает |
|---|---|
| `tools/deploy/publish.py` | выкладка сайта на VPS |
| `tools/deploy/remote.py` | удалённые команды/загрузка файлов |
| `tools/monitor.py` | проверка сайта, данных, API, сертификата |
| `tools/venue_report.py`, `venue_report_pdf.py` | отчёты площадкам |
| `tools/push_reminders.py`, `push_soon` | push-напоминания |
| `tools/digest.py` | дайджест изменений |
| `tools/analytics_report.py` | отчёт аналитики |
| `tools/source_check_agent.py` | выполняет кнопки «Проверить» из админки |
| `tools/uptimerobot.py` | интеграция с UptimeRobot |

## 7. Автоматизация на сервере

Вся автоматизация вынесена на VPS: `/opt/afisha-automation/tools`.  
Скрипт-запускатель: `/opt/afisha-automation/tools/run_automation.sh`.  
Настройки: `/etc/afisha/automation.env`.

| Задача | Расписание (UTC) | Что делает |
|---|---|---|
| `vk` | 04:00 | ВК: сбор, OCR, черновики, импорт |
| `source-agent` | каждую минуту | очередь кнопок «Проверить» из админки |
| `monitor` | каждые 5 минут | доступность сайта, данных и API |
| `concerts` | 04:30 | Kassir / QuickTickets / афиши учреждений |
| `aggregators` | 04:45 | HTML-афиши и агрегаторы по правилам группы |
| `dedupe` | 04:50 | проверка дублей в админке |
| `push-reminders` | 05:00 | push за день |
| `push-soon` | 05:00–17:00 каждый час | push за пару часов |
| `venue-report` | понедельник 05:05 | отчёт площадкам |
| `digest` | раз в 3 дня, 05:00 | дайджест изменений |
| кино | 04:00 | существующий таймер `afisha-cinema.timer` |

Курган — UTC+5, поэтому 04:00 UTC = 09:00 по Кургану.

Локальные задачи Windows отключены. `tools/fix-tasks.cmd` теперь только выключает их и напоминает, что автоматизация работает на сервере. Старые `.cmd`-обёртки оставлены для ручного запуска и отладки.

Задач QuickTickets на компьютере нет. Проверка и обновление запускаются только вручную:

- `tools/quicktickets-manual.cmd` — поставить задание QuickTickets и выполнить его локально;
- `tools/apply-server-changes.cmd` — после проверки пересобрать публичную афишу на сервере.

Автономное обновление Гулливера при этом идёт через ProSchools.

## 8. Конфиги и данные

| Файл | Что там |
|---|---|
| `tools/vk_sources.json` | сообщества ВК и привязка к площадкам |
| `tools/source_groups.json` | группы правил источников |
| `tools/title_overrides.json` | ручные исправления названий |
| `tools/genre_overrides.json` | ручные жанровые метки |
| `tools/out/` | рабочие выходы парсеров, логи, кэш, черновики |
| `tools/raw/` | кэш HTML |
| `tools/bin/` | локальные секреты, не коммитить |
| `app/data/` | актуальные данные сайта |

## 9. Правила изменений

1. Новый источник → добавить ссылку в админку и выбрать группу правил. Не писать отдельный парсер под каждую ссылку без причины.
2. Новая группа → добавить её в `tools/source_groups.json` и описать правила в этом файле.
3. Новая задача → добавить команду в `tools/run_automation.sh`, строку в `/etc/cron.d/afisha-automation`, описание в таблицу выше и проверку в `tools/check_project.py`.
4. Изменение сбора → сначала проверить командой `--dry-run`, затем применять. Перед массовыми изменениями сохранить текущие данные.
5. После правок запускать `python tools/check_project.py` и проверять, что старые задачи и API-маршруты на месте.
6. Секреты и локальные токены не коммитить.
