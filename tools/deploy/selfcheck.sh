#!/bin/bash
# Самопроверка сервера афиши: если nginx или аналитика упали — перезапускаем.
# Запускается systemd-таймером каждые 2 минуты.

LOG=/var/log/afisha-selfcheck.log
stamp() { date '+%F %T'; }

fail=0

if ! systemctl is-active --quiet nginx; then
  echo "$(stamp) nginx не работает — перезапуск" >> "$LOG"
  systemctl restart nginx
  fail=1
fi

if ! systemctl is-active --quiet afisha-analytics; then
  echo "$(stamp) afisha-analytics не работает — перезапуск" >> "$LOG"
  systemctl restart afisha-analytics
  fail=1
fi

HOST=85.198.101.95.nip.io
code=$(curl -sk -o /dev/null -w '%{http_code}' --max-time 10 -H "Host: $HOST" https://127.0.0.1/health.txt)
if [ "$code" != "200" ]; then
  echo "$(stamp) health.txt вернул $code — перезапуск nginx" >> "$LOG"
  systemctl restart nginx
  fail=1
fi

acode=$(curl -s -o /dev/null -w '%{http_code}' --max-time 10 http://127.0.0.1:8799/api/going)
if [ "$acode" != "200" ]; then
  echo "$(stamp) API аналитики вернул $acode — перезапуск afisha-analytics" >> "$LOG"
  systemctl restart afisha-analytics
  fail=1
fi

if [ "$fail" -eq 0 ]; then
  echo "$(stamp) ok" >> "$LOG"
fi

# держим журнал компактным
tail -n 2000 "$LOG" > "$LOG.tmp" && mv "$LOG.tmp" "$LOG"
