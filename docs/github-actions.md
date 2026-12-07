# Автодеплой на VPS через GitHub Actions

Два пайплайна:

| Файл | Когда запускается | Что делает |
|---|---|---|
| `.github/workflows/deploy.yml` | пуш в `main` с изменениями в `app/**` | собирает `data.js`, версионирует css/js, заливает сайт в `/var/www/afisha` |
| `.github/workflows/deploy-backend.yml` | изменения `tools/admin_server.py`, `tools/build_data.py`, `tools/analytics_server.py` | обновляет серверный код и перезапускает `afisha-admin`, `afisha-analytics` |

Оба можно запустить вручную: **Actions → нужный workflow → Run workflow**.

## Секреты репозитория

Settings → Secrets and variables → Actions → **New repository secret**:

| Имя | Значение |
|---|---|
| `VPS_HOST` | `85.198.101.95` (или домен) |
| `VPS_USER` | `root` |
| `VPS_SSH_KEY` | приватный ключ целиком, от `-----BEGIN ... KEY-----` до `-----END ... KEY-----` |
| `SITE_DOMAIN` | `afisha-kurgan.ru` |

Ключ — тот же, что в `tools/bin/keys/afisha_vps` (в репозиторий он не попадает, `tools/bin/` в `.gitignore`).

## Что не перезаписывается

- `uploads/` — постеры площадок исключены из rsync.
- `out/` админки (`/opt/afisha-admin/out`) — состояние заявок, черновиков, мусора.
- nginx-конфиг — меняется вручную (`/etc/nginx/sites-available/afisha`), пайплайн его не трогает.

## Проверка после деплоя

Пайплайн сам дергает `https://afisha-kurgan.ru/health.txt` и падает, если сайт не ответил.

## Если ветка называется master

В обоих workflow заменить:

```yaml
branches: [main]
```

на

```yaml
branches: [master]
```

## Локальная проверка сборки

```powershell
python tools/build_data.py
python tools/deploy/ci_stage.py --out build/app
# build/app — ровно то, что уедет на сервер
```
