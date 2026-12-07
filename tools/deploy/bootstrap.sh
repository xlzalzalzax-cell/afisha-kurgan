#!/usr/bin/env bash
# Первичная настройка VPS под «Афишу · Курган».
#
#   bash bootstrap.sh example.ru admin@example.ru
#
# Что делает (Ubuntu 22.04/24.04, запускать от root):
#   1. ставит nginx, certbot, rsync, ufw
#   2. создаёт каталог /var/www/afisha и конфиг сайта
#   3. открывает 80/443 и включает файрвол
#   4. выпускает сертификат Let's Encrypt и включает редирект с http
#   5. кладёт health.txt, чтобы проверять живость сайта
#
# Повторный запуск безопасен: конфиг перезаписывается, сертификат не дублируется.

set -euo pipefail

DOMAIN="${1:-}"
EMAIL="${2:-}"
WEBROOT="/var/www/afisha"

if [[ -z "$DOMAIN" ]]; then
  echo "Использование: bash bootstrap.sh <домен> [email для Let's Encrypt]"
  echo "Пример:        bash bootstrap.sh afisha.example.ru admin@example.ru"
  exit 1
fi

if [[ $EUID -ne 0 ]]; then
  echo "Запускать от root: sudo bash bootstrap.sh $DOMAIN $EMAIL"
  exit 1
fi

echo "==> Обновляю пакеты"
export DEBIAN_FRONTEND=noninteractive
apt-get update -qq
apt-get install -y -qq nginx certbot python3-certbot-nginx rsync ufw curl >/dev/null

echo "==> Каталог сайта: $WEBROOT"
mkdir -p "$WEBROOT"
if [[ ! -f "$WEBROOT/index.html" ]]; then
  echo "Заглушка: залейте приложение через tools/deploy/publish.ps1" > "$WEBROOT/index.html"
fi
echo "ok $(date -u +%Y-%m-%dT%H:%M:%SZ)" > "$WEBROOT/health.txt"

echo "==> Конфиг nginx"
cat > /etc/nginx/sites-available/afisha <<NGINX
server {
    listen 80;
    listen [::]:80;
    server_name $DOMAIN;

    root $WEBROOT;
    index index.html;
    charset utf-8;

    gzip on;
    gzip_comp_level 5;
    gzip_min_length 512;
    gzip_types text/plain text/css application/javascript application/json
               application/manifest+json image/svg+xml application/xml;

    # service worker и данные не кэшируем: иначе обновления не доезжают
    location = /sw.js {
        add_header Cache-Control "no-store, must-revalidate";
        try_files \$uri =404;
    }
    location = /data/data.js {
        add_header Cache-Control "no-cache";
        try_files \$uri =404;
    }
    location = /health.txt {
        add_header Cache-Control "no-store";
        try_files \$uri =404;
    }

    # код и разметка: браузер обязан спросить сервер
    location ~* \.(css|js)$ {
        add_header Cache-Control "no-cache, must-revalidate";
        try_files \$uri =404;
    }
    location = /index.html {
        add_header Cache-Control "no-cache, must-revalidate";
    }

    # картинки и шрифты меняются редко — можно кэшировать надолго
    location ~* \.(png|jpg|jpeg|svg|webp|woff2?)$ {
        add_header Cache-Control "public, max-age=604800";
        try_files \$uri =404;
    }

    location / {
        try_files \$uri \$uri/ /index.html;
    }

    access_log /var/log/nginx/afisha.access.log;
    error_log  /var/log/nginx/afisha.error.log;
}
NGINX

ln -sf /etc/nginx/sites-available/afisha /etc/nginx/sites-enabled/afisha
rm -f /etc/nginx/sites-enabled/default

nginx -t
systemctl reload nginx
systemctl enable nginx >/dev/null 2>&1 || true

echo "==> Файрвол"
ufw allow OpenSSH >/dev/null 2>&1 || true
ufw allow 'Nginx Full' >/dev/null 2>&1 || true
ufw --force enable >/dev/null 2>&1 || true

echo "==> Сертификат Let's Encrypt для $DOMAIN"
if [[ -d "/etc/letsencrypt/live/$DOMAIN" ]]; then
  echo "    сертификат уже есть — обновляю конфиг"
  certbot install --cert-name "$DOMAIN" --nginx --non-interactive >/dev/null || true
else
  if [[ -n "$EMAIL" ]]; then
    certbot --nginx -d "$DOMAIN" --non-interactive --agree-tos -m "$EMAIL" --redirect
  else
    certbot --nginx -d "$DOMAIN" --non-interactive --agree-tos --register-unsafely-without-email --redirect
  fi
fi

systemctl reload nginx

echo
echo "Готово. Открывайте: https://$DOMAIN/"
echo "Проверка живости:   https://$DOMAIN/health.txt"
echo "Дальше с вашего ПК: .\\tools\\deploy\\publish.ps1 -Domain $DOMAIN -Host <IP>"
