#!/usr/bin/env python3
"""Забирает заявки площадок с сервера в черновики админки.

    python tools/import_submissions.py --token <админский токен>
    python tools/import_submissions.py --token ... --url https://85.198.101.95.nip.io
"""

from __future__ import annotations

import argparse
import json
import urllib.request
from datetime import datetime
from urllib.parse import quote
from pathlib import Path

ROOT = Path(__file__).resolve().parent
DRAFTS = ROOT / "out" / "drafts.json"
EVENTS = ROOT.parent / "app" / "data" / "events.json"


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--url", default="https://85.198.101.95.nip.io")
    ap.add_argument("--token", required=True)
    args = ap.parse_args()

    clean = args.token.strip().lstrip("\ufeff")
    endpoint = f"{args.url.rstrip('/')}/api/submissions"
    req = urllib.request.Request(endpoint, headers={"X-Admin-Token": clean})
    try:
        with urllib.request.urlopen(req, timeout=25) as resp:
            items = json.loads(resp.read().decode("utf-8")).get("submissions") or []
    except Exception as exc:  # noqa: BLE001
        print(f"не удалось получить заявки: {type(exc).__name__} {exc}")
        return 1

    if not items:
        print("Заявок нет.")
        return 0

    approved = [i for i in items if i.get("status") == "approved"]
    pending = [i for i in items if i.get("status") != "approved"]

    # доверенные площадки публикуются сразу
    published_now = 0
    if approved:
        events_file = EVENTS
        events_data = {"events": []}
        if events_file.exists():
            events_data = json.loads(events_file.read_text(encoding="utf-8"))
        known = {e.get("id") for e in events_data.get("events") or []}
        for item in approved:
            if item.get("id") in known:
                continue
            record = dict(item)
            record["status"] = "published"
            record["updated_at"] = datetime.now().isoformat(timespec="seconds")
            events_data.setdefault("events", []).append(record)
            published_now += 1
        events_data["count"] = len(events_data["events"])
        EVENTS.parent.mkdir(parents=True, exist_ok=True)
        EVENTS.write_text(json.dumps(events_data, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")

    data = {"events": []}
    if DRAFTS.exists():
        data = json.loads(DRAFTS.read_text(encoding="utf-8"))
    existing = {d.get("id") for d in data.get("events") or []}
    added = [i for i in pending if i.get("id") not in existing]
    data["events"] = (data.get("events") or []) + added
    data["count"] = len(data["events"])
    DRAFTS.parent.mkdir(parents=True, exist_ok=True)
    DRAFTS.write_text(json.dumps(data, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")

    print(f"заявок с сервера: {len(items)} · сразу в афишу: {published_now} · в черновики: {len(added)}")
    for item in added:
        print(f"  · {item.get('title')} · {(item.get('date_start') or '')[:16]} · {item.get('venue_id')}")
    if published_now:
        print("Не забудьте: python tools/build_data.py && publish.py")
    print("Дальше: .\\start-admin.ps1 → проверить и опубликовать")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
