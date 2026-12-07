#!/usr/bin/env python3
"""Собирает черновики трёх парсеров в один рабочий файл для админки.

    python tools/merge_drafts.py

Читает drafts-ktko.json, drafts-kassir.json, drafts-vk.json и пишет drafts.json.
Опубликованные (есть в app/data/events.json) и отклонённые (tools/out/rejected.json)
в рабочий список не попадают — поэтому после публикации они не возвращаются.
"""

from __future__ import annotations

import json
import sys
from datetime import datetime, timezone, timedelta
from pathlib import Path

ROOT = Path(__file__).resolve().parent
PROJECT = ROOT.parent
OUT = ROOT / "out"
DATA = PROJECT / "app" / "data"
TZ = timezone(timedelta(hours=5))

SOURCES = ("drafts-ktko.json", "drafts-kassir.json", "drafts-vk.json", "drafts-qt.json")


def load(path: Path, key: str = "events") -> list[dict]:
    if not path.exists():
        return []
    try:
        return json.loads(path.read_text(encoding="utf-8")).get(key, [])
    except (json.JSONDecodeError, OSError):
        return []


def main() -> int:
    published = {e["id"] for e in load(DATA / "events.json")}
    rejected = set(load(OUT / "rejected.json", "ids"))

    merged: dict[str, dict] = {}
    stats: dict[str, int] = {}
    for name in SOURCES:
        events = load(OUT / name)
        kept = 0
        for event in events:
            event_id = event.get("id")
            if not event_id or event_id in published or event_id in rejected:
                continue
            if event_id not in merged:
                merged[event_id] = event
                kept += 1
        stats[name] = kept

    events = sorted(merged.values(), key=lambda e: e.get("date_start") or "")
    payload = {
        "generated_at": datetime.now(TZ).isoformat(timespec="seconds"),
        "count": len(events),
        "events": events,
    }
    (OUT / "drafts.json").write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")

    print(f"Черновиков к проверке: {len(events)} -> tools/out/drafts.json")
    for name, kept in stats.items():
        print(f"  {name}: {kept}")
    print(f"  опубликовано (не показываем): {len(published)}, отклонено: {len(rejected)}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
