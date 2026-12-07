#!/usr/bin/env python3
"""Еженедельный отчёт площадкам: просмотры и переходы «Купить».

    python tools/venue_report.py --token <админский токен>
    python tools/venue_report.py --token ... --dry-run

Каждой площадке уходит сообщение в её канал (Telegram), если он настроен
на сервере: переменная VENUE_CHATS="venue_id:chat_id,...".
"""

from __future__ import annotations

import argparse
import json
import urllib.request
from collections import defaultdict

DEFAULT_URL = "https://85.198.101.95.nip.io"


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--url", default=DEFAULT_URL)
    ap.add_argument("--token", required=True)
    ap.add_argument("--dry-run", action="store_true")
    args = ap.parse_args()

    base = args.url.rstrip("/")
    token = args.token.strip().lstrip("\ufeff")

    req = urllib.request.Request(f"{base}/api/stats", headers={"X-Admin-Token": token})
    with urllib.request.urlopen(req, timeout=25) as resp:
        data = json.loads(resp.read().decode("utf-8"))

    by_venue: dict[str, list[dict]] = defaultdict(list)
    for row in data.get("events") or []:
        by_venue[row.get("venue_id") or "—"].append(row)

    if not by_venue:
        print("Статистики пока нет.")
        return 0

    sent = 0
    for venue_id, rows in sorted(by_venue.items()):
        views = sum(r.get("views", 0) for r in rows)
        clicks = sum(r.get("clicks", 0) for r in rows)
        top = sorted(rows, key=lambda r: -r.get("clicks", 0))[:3]
        lines = [
            "Афиша Кургана · неделя",
            f"Просмотры карточек: {views}",
            f"Переходы «Купить»: {clicks}",
        ]
        if top:
            lines.append("Лидеры:")
            for r in top:
                lines.append(f"· {r.get('title')} — {r.get('views', 0)} / {r.get('clicks', 0)}")
        text = "\n".join(lines)

        print(f"\n{venue_id}: {views} просмотров, {clicks} кликов")
        for line in lines[1:]:
            print("  " + line)

        if args.dry_run:
            continue
        try:
            payload = json.dumps({"venue_id": venue_id, "text": text}).encode()
            req = urllib.request.Request(
                f"{base}/api/notify-venue", data=payload, method="POST",
                headers={"Content-Type": "application/json", "X-Admin-Token": token})
            with urllib.request.urlopen(req, timeout=15) as resp:
                result = json.loads(resp.read().decode("utf-8"))
            if result.get("sent"):
                sent += 1
                print("  отправлено")
            else:
                print("  не отправлено:", result.get("reason", "нет канала"))
        except Exception as exc:  # noqa: BLE001
            print("  ошибка отправки:", type(exc).__name__, exc)

    if not args.dry_run:
        print(f"\nОтправлено площадкам: {sent} из {len(by_venue)}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
