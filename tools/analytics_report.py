#!/usr/bin/env python3
"""Отчёт по аналитике афиши.

    python tools/analytics_report.py --url https://85.198.101.95.nip.io --token <секрет>
    python tools/analytics_report.py --token <секрет> --top 15

Показывает просмотры карточек и переходы «Купить» — то, что нужно площадкам.
"""

from __future__ import annotations

import argparse
import json
import urllib.request


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--url", default="https://85.198.101.95.nip.io")
    ap.add_argument("--token", required=True)
    ap.add_argument("--top", type=int, default=20)
    args = ap.parse_args()

    endpoint = f"{args.url.rstrip('/')}/api/stats"
    req = urllib.request.Request(endpoint, headers={"X-Admin-Token": args.token.strip().lstrip("\ufeff")})
    try:
        with urllib.request.urlopen(req, timeout=25) as resp:
            data = json.loads(resp.read().decode("utf-8"))
    except Exception as exc:  # noqa: BLE001
        print(f"не удалось получить статистику: {type(exc).__name__} {exc}")
        return 1

    rows = data.get("events") or []
    print(f"Обновлено: {data.get('updated', '—')}")
    print(f"Просмотров: {data.get('total_views', 0)} · переходов «Купить»: {data.get('total_clicks', 0)}")
    if not rows:
        print("Пока пусто — статистика появится после первых просмотров.")
        return 0

    print()
    print(f"{'событие':<44} {'дата':<17} {'смотр':>6} {'куп.':>5} {'CTR':>6}")
    print("-" * 82)
    for row in rows[: args.top]:
        title = (row.get("title") or row.get("id") or "")[:42]
        date = (row.get("date_start") or "")[:16]
        views = row.get("views", 0)
        clicks = row.get("clicks", 0)
        ctr = f"{clicks / views * 100:.0f}%" if views else "—"
        print(f"{title:<44} {date:<17} {views:>6} {clicks:>5} {ctr:>6}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
