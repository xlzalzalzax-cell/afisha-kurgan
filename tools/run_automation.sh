#!/bin/bash
# Server-side automation runner. Cron calls it with a task name.
set -u
cd /opt/afisha-automation || exit 1
set -a
[ -f /etc/afisha/analytics.env ] && . /etc/afisha/analytics.env
[ -f /etc/afisha/automation.env ] && . /etc/afisha/automation.env
set +a
export AFISHA_ANALYTICS_TOKEN="${ANALYTICS_TOKEN:-${AFISHA_ANALYTICS_TOKEN:-}}"
# QuickTickets on the VPS is blocked by DDoS-Guard and heavy for 1 GB RAM.
# Server uses ProSchools fallback; manual QuickTickets runs on the desktop.
export AFISHA_SKIP_QUICKTICKETS=1
export PATH="/opt/node22/bin:/usr/local/sbin:/usr/local/bin:/usr/sbin:/usr/bin:/sbin:/bin"
export PYTHONIOENCODING=utf-8
# Chrome must have a writable home; keep it outside /tmp so it survives reboot.
export HOME="/opt/afisha-automation/home"
export XDG_CONFIG_HOME="$HOME/.config"
mkdir -p "$XDG_CONFIG_HOME"
LOG_DIR="/opt/afisha-automation/tools/out"
mkdir -p "$LOG_DIR" "$LOG_DIR/vk" "$LOG_DIR/reports" "$LOG_DIR/raw"
LOG="$LOG_DIR/cron-$1.log"
exec >> "$LOG" 2>&1
echo "=== $(date -Is) $1 ==="

case "${1:-}" in
  vk)
    "$NODE" tools/vk_parse.mjs
    "$NODE" tools/vk_events_parse.mjs
    python3 -X utf8 tools/vk_ocr.py --max-images 1
    python3 -X utf8 tools/vk_to_drafts.py --merge --explain
    python3 -X utf8 tools/vk_import_server.py --url "$AFISHA_URL"
    ;;
  concerts)
    python3 -X utf8 tools/concerts_refresh.py --collect --url "$AFISHA_URL"
    ;;
  aggregators)
    python3 -X utf8 tools/aggregators_update.py --url "$AFISHA_URL"
    ;;
  dedupe)
    python3 -X utf8 tools/dedupe_admin.py --apply --url "$AFISHA_URL"
    ;;
  source-agent)
    python3 -X utf8 tools/source_check_agent.py --once --url "$AFISHA_URL"
    ;;
  monitor)
    python3 -X utf8 tools/monitor.py
    ;;
  digest)
    python3 -X utf8 tools/digest.py --no-dedupe --no-import
    ;;
  venue-report)
    python3 -X utf8 tools/venue_report_pdf.py --url "$AFISHA_URL" --token "$AFISHA_ADMIN_TOKEN" --all
    python3 -X utf8 tools/venue_report.py --url "$AFISHA_URL" --token "$AFISHA_ADMIN_TOKEN"
    ;;
  push-reminders)
    python3 -X utf8 tools/push_reminders.py --url "$AFISHA_URL" --token "$AFISHA_ADMIN_TOKEN"
    ;;
  push-soon)
    python3 -X utf8 tools/push_reminders.py --url "$AFISHA_URL" --token "$AFISHA_ADMIN_TOKEN" --window soon
    ;;
  *)
    echo "unknown task: ${1:-}"
    exit 2
    ;;
esac
