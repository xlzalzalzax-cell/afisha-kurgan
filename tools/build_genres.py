#!/usr/bin/env python3
"""Проставляет жанровые метки событиям: у одного события может быть несколько.

    python tools/build_genres.py            # записать в events.json
    python tools/build_genres.py --dry-run  # только показать

Метки берутся из жанра источника и ключевых слов в названии/описании:
драма, комедия, мюзикл, концерт, спектакль, балет, музыка, сказка и т. п.
"""

from __future__ import annotations

import argparse
import json
import re
import sys
from collections import Counter
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
EVENTS = ROOT / "app" / "data" / "events.json"
OVERRIDES = ROOT / "tools" / "genre_overrides.json"

BASE_BY_GENRE = {
    "Концерт": ["Концерт", "Музыка"],
    "Спектакль": ["Спектакль"],
    "Балет": ["Балет", "Спектакль", "Музыка"],
    "Лекция": ["Лекция"],
    "Экскурсия": ["Экскурсия"],
    "Выставка": ["Выставка"],
}

RULES = [
    (r"комеди", "Комедия"),
    (r"драм(?!театр)|трагик|трагед", "Драма"),
    (r"мюзикл", "Мюзикл"),
    (r"оперетт", "Оперетта"),
    (r"сказк|сказочн", "Сказка"),
    (r"балет", "Балет"),
    (r"опер[аыу]|оперн", "Опера"),
    (r"спектакл|постановк|премьер", "Спектакль"),
    (r"концерт", "Концерт"),
    (r"симфон|оркестр|ансамбл|хор[а-я]*|орган|джаз|\bрок\b|классик|музык", "Музыка"),
    (r"стендап|stand-?up|юмор|смешн", "Юмор"),
    (r"экскурс", "Экскурсия"),
    (r"лекци|лектор", "Лекция"),
    (r"выставк|экспозиц", "Выставка"),
    (r"мастер-класс", "Мастер-класс"),
    (r"ёлка|елка|новогодн", "Новый год"),
    (r"детск|для детей|малыш", "Детям"),
]

MAX_TAGS = 5


def load_overrides() -> dict:
    if not OVERRIDES.exists():
        return {"venues": {}, "titles": [], "ids": {}}
    import json as _json
    data = _json.loads(OVERRIDES.read_text(encoding="utf-8"))
    return {
        "venues": data.get("venues") or {},
        "titles": data.get("titles") or [],
        "ids": data.get("ids") or {},
    }


def genres_for(event: dict, overrides: dict | None = None) -> list[str]:
    overrides = overrides or {"venues": {}, "titles": [], "ids": {}}
    text = " ".join(str(event.get(k) or "") for k in ("title", "description", "genre")).lower()

    tags: list[str] = []
    # 1. жанры по умолчанию для площадки
    for base in overrides["venues"].get(event.get("venue_id") or "", []):
        tags.append(base)
    for base in BASE_BY_GENRE.get(event.get("genre") or "", []):
        tags.append(base)

    # 2. ключевые слова в тексте
    for pattern, label in RULES:
        if re.search(pattern, text) and label not in tags:
            tags.append(label)

    # 3. ручные добавки по названию и по id
    title = str(event.get("title") or "").lower()
    for rule in overrides["titles"]:
        if rule.get("match", "").lower() in title:
            for label in rule.get("genres") or []:
                if label not in tags:
                    tags.append(label)
    for label in overrides["ids"].get(event.get("id") or "", []):
        if label not in tags:
            tags.append(label)

    # порядок: сначала то, что важнее для выбора
    priority = ["Спектакль", "Драма", "Комедия", "Мюзикл", "Опера", "Балет", "Концерт", "Музыка",
                "Новый год", "Сказка", "Приключения", "Юмор", "Детям", "Лекция", "Экскурсия",
                "Выставка", "Мастер-класс"]
    unique: list[str] = []
    for tag in tags:
        if tag not in unique:
            unique.append(tag)
    unique.sort(key=lambda t: priority.index(t) if t in priority else len(priority))
    return unique[:MAX_TAGS]


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--dry-run", action="store_true")
    args = ap.parse_args()

    data = json.loads(EVENTS.read_text(encoding="utf-8"))
    overrides = load_overrides()
    counter: Counter[str] = Counter()

    print(f"ручных правил: площадок {len(overrides['venues'])}, названий {len(overrides['titles'])}, id {len(overrides['ids'])}")

    for event in data["events"]:
        genres = genres_for(event, overrides)
        event["genres"] = genres
        counter.update(genres)

    print(f"событий: {len(data['events'])}")
    print("метки:", dict(counter.most_common()))
    for event in data["events"][:5]:
        print("  ·", event["title"][:44], "→", ", ".join(event["genres"]) or "—")

    if args.dry_run:
        print("dry-run: файл не изменён")
        return 0

    EVENTS.write_text(json.dumps(data, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print("записано в", EVENTS)
    return 0


if __name__ == "__main__":
    sys.exit(main())
