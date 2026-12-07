#!/usr/bin/env python3
"""Сборка данных для приложения: валидация + app/data/data.js.

Приложение читает window.AFISHA_DATA, поэтому открывается даже с file://
и не зависит от CORS. JSON остаётся каноническим источником для инструментов.

    python tools/build_data.py
"""

from __future__ import annotations

import json
import sys
from datetime import datetime, timezone, timedelta
from pathlib import Path

ROOT = Path(__file__).resolve().parent
PROJECT = ROOT.parent
APP_DATA = PROJECT / "app" / "data"
OUT = ROOT / "out"
TZ = timezone(timedelta(hours=5))

# Курган и окрестности — защита от «координат из другого города»
BBOX = {"lat": (55.30, 55.55), "lng": (65.20, 65.50)}
REQUIRED_VENUE = ("id", "name", "address", "lat", "lng")
REQUIRED_EVENT = ("id", "title", "date_start", "venue_id", "source", "status")


def fail(errors: list[str], msg: str) -> None:
    errors.append(msg)


def main() -> int:
    venues = json.loads((APP_DATA / "venues.json").read_text(encoding="utf-8"))["venues"]
    events = json.loads((APP_DATA / "events.json").read_text(encoding="utf-8"))["events"]
    errors: list[str] = []
    warnings: list[str] = []

    # ручные правки заголовков (например, фамилия в середине названия)
    ov_path = ROOT / "title_overrides.json"
    overrides = json.loads(ov_path.read_text(encoding="utf-8")) if ov_path.exists() else {}
    applied = 0
    for e in events:
        fixed = overrides.get(e.get("source_url") or "")
        if fixed and fixed != e["title"]:
            e["title"] = fixed
            applied += 1

    ids: set[str] = set()
    for v in venues:
        for f in REQUIRED_VENUE:
            if v.get(f) in (None, ""):
                fail(errors, f"venue {v.get('id')}: нет поля {f}")
        if v["id"] in ids:
            fail(errors, f"дубль venue id: {v['id']}")
        ids.add(v["id"])
        try:
            lat, lng = float(v["lat"]), float(v["lng"])
        except (TypeError, ValueError):
            fail(errors, f"venue {v['id']}: координаты не числа")
            continue
        if not (BBOX["lat"][0] <= lat <= BBOX["lat"][1] and BBOX["lng"][0] <= lng <= BBOX["lng"][1]):
            fail(errors, f"venue {v['id']}: координаты вне Кургана ({lat}, {lng})")
    venue_ids = {v["id"] for v in venues}

    now = datetime.now(TZ)
    seen: set[str] = set()
    published = []
    for e in events:
        for f in REQUIRED_EVENT:
            if e.get(f) in (None, ""):
                fail(errors, f"event {e.get('id')}: нет поля {f}")
        if e["id"] in seen:
            fail(errors, f"дубль event id: {e['id']}")
        seen.add(e["id"])
        if e["venue_id"] not in venue_ids:
            fail(errors, f"event {e['id']}: неизвестная площадка {e['venue_id']}")
        try:
            dt = datetime.fromisoformat(e["date_start"])
        except ValueError:
            fail(errors, f"event {e['id']}: дата не парсится ({e['date_start']})")
            continue
        if dt.tzinfo is None:
            fail(errors, f"event {e['id']}: у даты нет часового пояса")
        if dt < now - timedelta(days=1):
            warnings.append(f"прошедшее событие: {e['title']} ({e['date_start'][:10]})")
        pmin, pmax = e.get("price_min"), e.get("price_max")
        if pmin is not None and pmax is not None and pmin > pmax:
            fail(errors, f"event {e['id']}: price_min {pmin} > price_max {pmax}")
        if e.get("is_free") and (pmin or 0) > 0:
            warnings.append(f"{e['title']}: is_free=True, но цена {pmin}")
        url = e.get("ticket_url") or ""
        if url and not url.startswith("https://"):
            fail(errors, f"event {e['id']}: ticket_url не https ({url[:40]})")
        if not url:
            warnings.append(f"без ссылки на покупку: {e['title']}")
        if e.get("status") != "published":
            continue
        published.append({
            **{k: v for k, v in e.items() if k not in ("external_id", "place_raw")},
            "date_start": dt.isoformat(),
        })

    published.sort(key=lambda e: e["date_start"])
    # порядок площадок — по числу событий, чтобы карта начиналась с активной
    counts: dict[str, int] = {}
    for e in published:
        counts[e["venue_id"]] = counts.get(e["venue_id"], 0) + 1
    venues.sort(key=lambda v: (-counts.get(v["id"], 0), v["id"]))

    if errors:
        print("ОШИБКИ ВАЛИДАЦИИ:")
        for e in errors:
            print("  x", e)
    if warnings:
        print(f"Предупреждения ({len(warnings)}):")
        for w in warnings[:12]:
            print("  !", w)

    payload = {
        "meta": {
            "city": "Курган",
            "generated_at": now.isoformat(timespec="seconds"),
            "events_total": len(published),
            "venues_total": len(venues),
            "ticket_links": sum(1 for e in published if e.get("ticket_url")),
        },
        "venues": venues,
        "events": published,
    }
    APP_DATA.mkdir(parents=True, exist_ok=True)
    js = "/* Сгенерировано tools/build_data.py — не редактировать вручную. */\n" \
         "window.AFISHA_DATA = " + json.dumps(payload, ensure_ascii=False, indent=1) + ";\n"
    (APP_DATA / "data.js").write_text(js, encoding="utf-8")

    print(f"\nСобрано: {len(published)} событий, {len(venues)} площадок -> app/data/data.js")
    print(f"Ссылок на покупку: {payload['meta']['ticket_links']}")
    if applied:
        print(f"Ручных правок заголовков применено: {applied}")
    if errors:
        print("Сборка завершена с ошибками — приложение получит частичные данные.")
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
