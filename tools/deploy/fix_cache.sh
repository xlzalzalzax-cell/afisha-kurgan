#!/usr/bin/env bash
# Кэширование: код и разметка всегда перепроверяются, картинки — надолго.
set -euo pipefail

python3 - <<'PY'
from pathlib import Path

path = Path('/etc/nginx/sites-available/afisha')
text = path.read_text()

old = '''    location ~* \\.(css|js|png|jpg|jpeg|svg|webp|woff2?)$ {
        add_header Cache-Control "public, max-age=604800";
        try_files $uri =404;
    }'''

new = '''    # код и разметка: браузер обязан спросить сервер
    location ~* \\.(css|js)$ {
        add_header Cache-Control "no-cache, must-revalidate";
        try_files $uri =404;
    }

    location = /index.html {
        add_header Cache-Control "no-cache, must-revalidate";
    }

    # картинки и шрифты меняются редко — можно кэшировать надолго
    location ~* \\.(png|jpg|jpeg|svg|webp|woff2?)$ {
        add_header Cache-Control "public, max-age=604800";
        try_files $uri =404;
    }'''

if old in text:
    path.write_text(text.replace(old, new))
    print('конфиг обновлён')
elif 'no-cache, must-revalidate' in text:
    print('уже обновлён')
else:
    raise SystemExit('блок кэширования не найден — проверьте конфиг вручную')
PY

nginx -t
systemctl reload nginx
echo reloaded
