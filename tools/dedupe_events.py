#!/usr/bin/env python3
"""Ищет дубли мероприятий и отправляет менее полную запись в админку.

    python tools/dedupe_events.py                 # точные и похожие дубли
    python tools/dedupe_events.py --dry-run       # только показать
    python tools/dedupe_events.py --no-fuzzy      # только точные совпадения
    python tools/dedupe_events.py --window 30     # допуск по времени, минуты

Дубль — это совпадение площадки и даты плюс:
  · одинаковое время (с точностью до минуты) и похожее название, или
  · название отличается оформлением (кавычки, «балет», «концерт») при времени
    в пределах допуска.

Разные сеансы одного спектакля (10:00 и 13:00) дублями не считаются.

Из пары остаётся запись, где больше данных (фото, описание, цена, билеты,
возраст, теги). Вторая уходит в out/drafts.json с пометкой «на проверку».
"""

from __future__ import annotations

import argparse
import difflib
import json
import re
import sys
from collections import defaultdict
from datetime import datetime, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
EVENTS = ROOT / "app" / "data" / "events.json"
DRAFTS = ROOT / "tools" / "out" / "drafts.json"

STOPWORDS = re.compile(
    r"\b(балет|концерт|спектакль|опера|мюзикл|шоу|премьера|постановка|вечер|программа)\b",
    re.IGNORECASE,
)


def norm_title(text: str) -> str:
    text = (text or "").lower().replace("ё", "е")
    text = re.sub(r"[«»\"'`\-–—:,.!?()\[\]]", " ", text)
    text = STOPWORDS.sub(" ", text)
    return re.sub(r"\s+", " ", text).strip()


def similarity(a: str, b: str) -> float:
    if not a or not b:
        return 0.0
    if a == b or a in b or b in a:
        return 1.0
    return difflib.SequenceMatcher(None, a, b).ratio()


def minutes_of(iso: str) -> int:
    try:
        return int(iso[11:13]) * 60 + int(iso[14:16])
    except (ValueError, IndexError):
        return -10_000


def score(event: dict) -> int:
    """Насколько запись полная: фото важнее описания, описание важнее цены."""
    return sum([
        3 if event.get("image_url") else 0,
        2 if (event.get("description") or "").strip() else 0,
        1 if event.get("price_min") is not None else 0,
        1 if event.get("price_max") is not None else 0,
        1 if event.get("ticket_url") else 0,
        1 if event.get("age_limit") else 0,
        1 if event.get("tags") else 0,
        1 if event.get("hall") else 0,
        1 if event.get("source_url") else 0,
    ])


def detail(event: dict) -> str:
    parts = []
    if event.get("price_min") is not None:
        parts.append(f"цена {event['price_min']}")
    if event.get("description"):
        parts.append("описание")
    if event.get("image_url"):
        parts.append("фото")
    if event.get("ticket_url"):
        parts.append("билеты")
    return ", ".join(parts) or "минимум данных"


def read_json(path: Path, default: dict) -> dict:
    if not path.exists():
        return default
    return json.loads(path.read_text(encoding="utf-8"))


def write_json(path: Path, data: dict) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(data, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")


def find_pairs(events: list[dict], fuzzy: bool, window: int, threshold: float) -> list[tuple[dict, dict, str]]:
    """Возвращает пары (полная, менее полная, причина)."""
    by_day: dict[tuple, list[dict]] = defaultdict(list)
    for event in events:
        by_day[(event.get("venue_id"), (event.get("date_start") or "")[:10])].append(event)

    pairs: list[tuple[dict, dict, str]] = []
    for group in by_day.values():
        if len(group) < 2:
            continue
        group.sort(key=lambda e: (e.get("date_start") or ""))
        used: set[str] = set()

        for i in range(len(group)):
            for j in range(i + 1, len(group)):
                a, b = group[i], group[j]
                if a["id"] in used or b["id"] in used:
                    continue

                same_time = (a.get("date_start") or "")[:16] == (b.get("date_start") or "")[:16]
                close_time = abs(minutes_of(a.get("date_start", "")) - minutes_of(b.get("date_start", ""))) <= window
                ratio = similarity(norm_title(a.get("title")), norm_title(b.get("title")))

                if same_time:
                    # то же время: названия должны совпадать или почти совпадать
                    if ratio < threshold:
                        continue
                    reason = "дубль"
                else:
                    # разное время: только при очень похожем названии и небольшом разбросе
                    if not fuzzy or not close_time or ratio < 0.95:
                        continue
                    reason = "похожее название"

                rich, poor = (a, b) if score(a) >= score(b) else (b, a)
                used.add(poor["id"])
                pairs.append((rich, poor, reason))

    return pairs


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--dry-run", action="store_true")
    ap.add_argument("--no-fuzzy", action="store_true", help="только точные совпадения")
    ap.add_argument("--window", type=int, default=30, help="допуск по времени в минутах")
    ap.add_argument("--threshold", type=float, default=0.82, help="порог похожести названий")
    args = ap.parse_args()

    data = read_json(EVENTS, {"events": []})
    events = data.get("events") or []

    pairs = find_pairs(events, fuzzy=not args.no_fuzzy, window=args.window, threshold=args.threshold)

    print(f"событий: {len(events)} | дублей найдено: {len(pairs)}")
    rejected: list[dict] = []
    for rich, poor, reason in pairs:
        poor = dict(poor)
        poor["review_reason"] = reason
        poor["duplicate_of"] = rich.get("id")
        poor["review_note"] = (
            f"Совпадает с «{rich.get('title')}» ({rich.get('date_start')}). "
            f"В этой записи: {detail(poor)}; в оставленной: {detail(rich)}."
        )
        rejected.append(poor)
        print(f"  · [{reason}] {poor['title'][:40]} | {poor['date_start'][:16]} → оставлен «{rich['title'][:34]}»")

    if args.dry_run:
        print("dry-run: файлы не изменены")
        return 0

    if rejected:
        drafts = read_json(DRAFTS, {"events": []})
        existing = {d.get("id") for d in drafts.get("events") or []}
        added = [d for d in rejected if d.get("id") not in existing]
        drafts["events"] = (drafts.get("events") or []) + added
        drafts["generated_at"] = datetime.now(timezone.utc).isoformat(timespec="seconds")
        drafts["count"] = len(drafts["events"])
        write_json(DRAFTS, drafts)
        print(f"отправлено в админку: {len(added)}")

        removed = {d["id"] for d in rejected}
        data["events"] = [e for e in events if e.get("id") not in removed]
        data["count"] = len(data["events"])
        data["generated_at"] = datetime.now(timezone.utc).isoformat(timespec="seconds")
        write_json(EVENTS, data)
        print(f"осталось событий: {len(data['events'])}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
