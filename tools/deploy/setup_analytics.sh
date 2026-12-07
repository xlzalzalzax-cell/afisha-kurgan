#!/usr/bin/env bash
# Ставит сервис аналитики на сервер и подключает его к nginx.
#
#   bash setup_analytics.sh <токен>
#
# Что делает:
#   1. кладёт analytics_server.py в /opt/afisha
#   2. создаёт /etc/afisha/analytics.env с токеном
#   3. поднимает systemd-сервис afisha-analytics
#   4. проксирует /api/ и /go/ через nginx
set -euo pipefail

TOKEN="${1:-}"
WEBROOT="/var/www/afisha"
APP_DIR="/opt/afisha"
SERVICE="afisha-analytics"

if [[ -z "$TOKEN" ]]; then
  echo "Использование: bash setup_analytics.sh <токен>"
  exit 1
fi
if [[ $EUID -ne 0 ]]; then
  echo "Запускать от root"
  exit 1
fi

echo "==> Каталоги"
mkdir -p "$APP_DIR" /etc/afisha
cp /root/analytics_server.py "$APP_DIR/analytics_server.py"
chmod 644 "$APP_DIR/analytics_server.py"

if [[ ! -f /etc/afisha/analytics.env ]]; then
  printf 'ANALYTICS_TOKEN=%s\n' "$TOKEN" > /etc/afisha/analytics.env
  chmod 600 /etc/afisha/analytics.env
  echo "    токен записан в /etc/afisha/analytics.env"
else
  echo "    токен уже есть — оставляю прежний"
fi

echo "==> systemd"
cat > "/etc/systemd/system/${SERVICE}.service" <<UNIT
[Unit]
Description=Afisha Kurgan analytics
After=network.target

[Service]
Type=simple
WorkingDirectory=${APP_DIR}
EnvironmentFile=/etc/afisha/analytics.env
ExecStart=/usr/bin/python3 ${APP_DIR}/analytics_server.py --port 8799 --data-dir ${WEBROOT}/data --out-dir ${APP_DIR}
Restart=always
RestartSec=3
User=www-data
Group=www-data

[Install]
WantedBy=multi-user.target
UNIT

chown -R www-data:www-data "$APP_DIR"
systemctl daemon-reload
systemctl enable --now "$SERVICE" >/dev/null 2>&1
sleep 1
systemctl is-active "$SERVICE"

echo "==> nginx"
python3 - <<'PY'
from pathlib import Path

path = Path('/etc/nginx/sites-available/afisha')
text = path.read_text()

if 'location /api/' in text:
    print('    проксирование уже настроено')
else:
    marker = '    location / {'
    proxy = '''    # аналитика: просмотры и переходы «Купить»
    location /api/ {
        proxy_pass http://127.0.0.1:8799;
        proxy_set_header Host $host;
        proxy_set_header X-Real-IP $remote_addr;
        proxy_set_header X-Forwarded-For $proxy_add_x_forwarded_for;
        proxy_read_timeout 10s;
    }

    location /go/ {
        proxy_pass http://127.0.0.1:8799;
        proxy_set_header Host $host;
        proxy_set_header X-Real-IP $remote_addr;
    }

'''
    if marker not in text:
        raise SystemExit('не найден блок location / — проверьте конфиг')
    path.write_text(text.replace(marker, proxy + marker, 1))
    print('    добавлены location /api/ и /go/')
PY

nginx -t
systemctl reload nginx
echo "==> проверка"
curl -s -o /dev/null -w "  track: %{http_code}\n" -X POST -H 'Content-Type: application/json' \
  -d '{"id":"check","kind":"view"}' http://127.0.0.1:8799/api/track || true
curl -s -o /dev/null -w "  stats без токена: %{http_code}\n" http://127.0.0.1:8799/api/stats || true
echo "Готово. Отчёт: python tools/analytics_report.py --token <токен>"
