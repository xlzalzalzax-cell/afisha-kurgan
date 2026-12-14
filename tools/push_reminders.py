#!/usr/bin/env python3
"""Push-напоминания: за день до событий из «Я иду».

    python tools/push_reminders.py --token <админский токен>
    python tools/push_reminders.py --token ... --dry-run
    python tools/push_reminders.py --token ... --days 1

Берёт подписки с сервера, события из локальной афиши, отправляет уведомление
и удаляет протухшие подписки (404/410).
"""

from __future__ import annotations

import argparse
import json
import os
import sys
import urllib.request
from collections import defaultdict
from datetime import datetime, timedelta, timezone
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent / "bin" / "pylib"))
sys.path.insert(0, str(Path(__file__).resolve().parent))

import webpush

ROOT = Path(__file__).resolve().parent
EVENTS = Path(os.environ.get("AFISHA_EVENTS_PATH") or (ROOT.parent / "app" / "data" / "events.json"))
if not EVENTS.exists():
    EVENTS = Path("/var/www/afisha/data/events.json")
TZ = timezone(timedelta(hours=5))


def api(base: str, path: str, token: str, payload: dict | None = None) -> dict:
    url = f"{base}{path}"
    headers = {"X-Admin-Token": token}
    if payload is None:
        req = urllib.request.Request(url, headers=headers)
    else:
        req = urllib.request.Request(url, data=json.dumps(payload).encode(),
                                     headers={**headers, "Content-Type": "application/json"}, method="POST")
    with urllib.request.urlopen(req, timeout=25) as resp:
        return json.loads(resp.read().decode("utf-8"))


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--url", default="https://85.198.101.95.nip.io")
    ap.add_argument("--token", required=True)
    ap.add_argument("--window", choices=["day", "soon"], default="day",
                    help="day — за день до события, soon — за пару часов")
    ap.add_argument("--dry-run", action="store_true")
    args = ap.parse_args()

    token = args.token.strip().lstrip("\ufeff")
    base = args.url.rstrip("/")

    try:
        subs = api(base, "/api/push/subscriptions", token).get("subscriptions") or []
    except Exception as exc:  # noqa: BLE001
        print("не удалось получить подписки:", type(exc).__name__, exc)
        return 1

    data = json.loads(EVENTS.read_text(encoding="utf-8"))
    events = {e["id"]: e for e in data.get("events") or [] if e.get("status", "published") == "published"}

    now = datetime.now(TZ)

    if args.window == "day":
        target = (now + timedelta(days=1)).strftime("%Y-%m-%d")
        picked = [e for e in events.values() if (e.get("date_start") or "").startswith(target)]
        title_prefix = "Завтра"
        print(f"подписок: {len(subs)} · событий на {target}: {len(picked)}")
    else:
        target = now.strftime("%Y-%m-%d")
        soon = []
        for e in events.values():
            start = e.get("date_start") or ""
            if not start.startswith(target):
                continue
            try:
                moment = datetime.fromisoformat(start)
            except ValueError:
                continue
            delta = (moment - now).total_seconds() / 3600
            if 1.0 <= delta <= 2.5:
                soon.append(e)
        picked = soon
        title_prefix = "Скоро"
        print(f"подписок: {len(subs)} · событий в ближайшие 2 часа: {len(picked)}")

    if not subs or not picked:
        return 0

    vapid = webpush.load_vapid()
    sent = removed = 0

    for sub in subs:
        prefs = sub.get("prefs") or {}
        if prefs.get(args.window) is False:
            continue
        going_ids = set(sub.get("events") or [])
        fav_ids = set(sub.get("favorites") or [])
        mine = [e for e in picked if e["id"] in going_ids or e["id"] in fav_ids]
        if not mine:
            continue
        mine.sort(key=lambda e: e.get("date_start") or "")
        lines = []
        for e in mine[:4]:
            mark = "✓" if e["id"] in going_ids else "★"
            lines.append(f"{mark} {S_time(e)} — {e.get('title')}")
        payload = {
            "title": f"{title_prefix}: {len(mine)} событ." if len(mine) > 1 else f"{title_prefix}: " + str(mine[0].get("title"))[:60],
            "body": "\n".join(lines),
            "url": "./#/profile",
        }
        print(f"  → {sub['endpoint'][:48]}… : {len(mine)} событий")
        if args.dry_run:
            continue

        ok, status = webpush.send(sub, payload, vapid)
        if ok:
            sent += 1
        elif status in (404, 410):
            removed += 1
            try:
                api(base, "/api/push/remove", token, {"endpoint": sub["endpoint"]})
            except Exception:  # noqa: BLE001
                pass
            print(f"    подписка удалена ({status})")
        else:
            print(f"    ошибка отправки: {status}")

    if args.dry_run:
        print("dry-run: ничего не отправлено")
    else:
        print(f"отправлено: {sent} · удалено подписок: {removed}")
    return 0


def S_time(event: dict) -> str:
    return (event.get("date_start") or "")[11:16]


if __name__ == "__main__":
    sys.exit(main())
