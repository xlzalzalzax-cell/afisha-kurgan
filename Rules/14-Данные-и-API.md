# 14. Данные и API

Дата: 2026-12-15.

## Публичные данные

### `app/data/events.json`

Канонический список событий. Основные поля:

| Поле | Значение |
|---|---|
| `id` | уникальный id |
| `title` | название |
| `date_start` | ISO-дата/время начала, обычно `+05:00` |
| `date_end` | конец периода (выставка/фестиваль), иначе пусто |
| `venue_id` | площадка |
| `genre`, `genres`, `tags` | жанр/метки для фильтров |
| `hall` | зал |
| `description`, `announce` | описание/анонс |
| `image_url` | постер |
| `age_limit` | `0+`, `6+`, `12+`, `16+`, `18+` или пусто |
| `price_min`, `price_max`, `price_text`, `is_free` | цена |
| `ticket_url`, `ticket_partner` | билеты |
| `source`, `source_url` | источник |
| `status` | `published`, `draft` и служебные состояния |
| `time_note` | «в часы работы», «весь день», «время уточняется» |
| `created_at`, `updated_at` | служебные даты |

### `app/data/venues.json`

Поля площадки:

- `id`, `name`, `short_name`, `map_label`;
- `address`, `lat`, `lng`;
- `kind`, `kind_label`;
- `phone`, `site_url`, `hours`, `office_hours`;
- `description`, `logo_url`, `photo_url`;
- `accent`, `halls`, `route_url`;
- `default_age_limit`;
- `status`.

### `app/data/data.js`

Генерируется `tools/build_data.py` из JSON. Содержит `window.AFISHA_DATA = { meta, venues, events }`.

Правило: **не редактировать вручную**. После изменения JSON запускать сборку.

## Сборка

```text
python tools/build_data.py
```

Что делает:

- валидирует поля;
- проверяет координаты Кургана;
- проверяет дубли id;
- применяет `title_overrides.json`;
- считает `meta.events_total`, `meta.venues_total`, `ticket_links`;
- пишет `app/data/data.js`.

На VPS используется `/opt/afisha-admin/tools/build_data.py`.

## Админские данные

Локально: `tools/out/`; на VPS: `/opt/afisha-admin/out/`.

| Файл | Назначение |
|---|---|
| `drafts.json` | черновики |
| `rejected.json` | id отклонённых/скрытых |
| `trash.json` | корзина (7 дней) |
| `sources.json` | источники событий |
| `source-groups.json` | группы и правила |
| `post-sources.json` | источники постов |
| `organizers.json` | площадки-организаторы |
| `admins.json` | администраторы (не коммитить, не публиковать) |
| `notifications.json` | уведомления |
| `venue-requests.json` | заявки площадок |
| `source-checks.json` | очередь проверок |
| `admin-log.jsonl` | журнал действий |

## Публичные API

Реализация — `tools/analytics_server.py` (и/или Nginx-прокси):

| Метод | Путь | Назначение |
|---|---|---|
| POST | `/api/track` | просмотр/клик |
| GET/POST | `/api/going` | счётчики «иду» |
| POST/GET | `/api/sync/save`, `/api/sync/load` | синхронизация профиля по коду |
| GET | `/api/push/key` | VAPID-ключ |
| POST | `/api/push/subscribe`, `/api/push/unsubscribe`, `/api/push/events` | push-напоминания |
| GET | `/go/<id>` | переход к билетам |
| GET/POST | `/api/org/state`, `/api/org/*` | запросы кабинета площадки |
| GET | `/api/submissions` | заявки (админский токен) |

## Админские API

Базовый путь: `/admin/api` (локально — `http://127.0.0.1:8790/admin/api`).

Основные:

- `POST /login`, `/logout`, `GET /me`;
- `GET /state` — площадки, публикации, черновики, корзина, счётчики;
- `POST /status` — опубликовать/отклонить/вернуть;
- `POST /bulk` — массовое изменение;
- `POST /update`, `/create`, `/restore`, `/purge`, `/empty-trash`;
- `POST /drafts/import`;
- `POST /venues/save`;
- `POST /deploy`;
- `GET/POST /sources`, `GET /source-groups`;
- `POST /sources/check`, `GET /sources/check-next`, `POST /sources/check-result`;
- `POST /export`, `GET /stats`;
- организаторы, заявки, площадки, уведомления.

Авторизация: сессия администратора или заголовок `X-Admin-Token` (сервисный токен). Значения токенов не хранить в правилах.

## API кабинета площадки

Базовый путь `/api/org` на локальном/серверном админ-сервисе:

- вход/регистрация;
- `state`, `venues`, `venues/available`;
- `event/save`, `event/delete`, `draft/save`, `draft/delete`;
- `profile`, `password`, `upload`;
- `metrics`, `notifications/read`;
- `venue-request`, `venue/remove`.

Токен кабинета хранится в браузере. Администратор и площадка — разные роли.

## Форматы и ограничения

- даты — ISO 8601, обычно с `+05:00`;
- время города — `Asia/Ekaterinburg`;
- `id` стабильны, не менять без необходимости;
- новые поля события/площадки должны быть описаны в правилах и учтены в `build_data.py`, если нужны сайту;
- `data.js` не источник правды;
- черновики не попадают в публичный `events.json`;
- `source=review` — служебная копия для проверки, не обычное событие;
- `age_limit` — строка.

## Правила

1. Не редактировать `data.js` руками.
2. При новых полях обновлять этот файл и профильные правила.
3. Не публиковать `admins.json`/токены в Rules или git.
4. Не менять API без обратной совместимости или явного решения.
5. После ручной правки JSON — пересобрать `data.js` и проверить счётчики.
6. При изменении публичных данных проверять `meta` и `events_total`.
