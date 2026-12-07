#!/usr/bin/env python3
"""Проверки поиска дублей: точные, похожие названия и разные сеансы.

    python tools/test_dedupe.py
"""

from __future__ import annotations

import importlib.util
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent
spec = importlib.util.spec_from_file_location("dedupe_events", ROOT / "dedupe_events.py")
mod = importlib.util.module_from_spec(spec)
spec.loader.exec_module(mod)

failures = 0


def check(name: str, condition: bool, detail: str = "") -> None:
    global failures
    if condition:
        print(f"  ✓ {name}")
    else:
        failures += 1
        print(f"  ✗ {name} {detail}")


def ev(event_id: str, title: str, start: str, price=None, image=False, desc=None):
    return {
        "id": event_id,
        "title": title,
        "date_start": start,
        "venue_id": "v1",
        "price_min": price,
        "image_url": "x" if image else None,
        "description": desc,
    }


def pairs(events, fuzzy=True, window=30, threshold=0.82):
    return mod.find_pairs(events, fuzzy=fuzzy, window=window, threshold=threshold)


print("Поиск дублей:")

# 1. Точный дубль: разное время не важно, названия совпадают
result = pairs([ev("a", "Щелкунчик", "2026-12-20T12:00", 600, True), ev("b", "Щелкунчик", "2026-12-20T12:00")])
check("точный дубль найден", len(result) == 1, f"пар: {len(result)}")
check("в дубль уходит менее полная запись", result and result[0][1]["id"] == "b")

# 2. Похожее название и время рядом — дубль
result = pairs([ev("a", "Балет «Щелкунчик»", "2026-12-20T12:00", 600, True), ev("b", "Щелкунчик", "2026-12-20T12:20")])
check("похожее название при близком времени — дубль", len(result) == 1, f"пар: {len(result)}")

# 3. Разные сеансы одного дня — не дубли
result = pairs([ev("a", "Щелкунчик", "2026-12-20T10:00", 600, True), ev("b", "Щелкунчик", "2026-12-20T13:00")])
check("разные сеансы не считаются дублем", len(result) == 0, f"пар: {len(result)}")

# 4. Разные события в одно время — не дубли
result = pairs([ev("a", "Щелкунчик", "2026-12-20T12:00", 600, True), ev("b", "Лебединое озеро", "2026-12-20T12:00")])
check("разные названия не склеиваются", len(result) == 0, f"пар: {len(result)}")

# 5. Без нечёткого режима близкое время не склеивается
result = pairs(
    [ev("a", "Балет «Щелкунчик»", "2026-12-20T12:00", 600, True), ev("b", "Щелкунчик", "2026-12-20T12:20")],
    fuzzy=False,
)
check("строгий режим игнорирует близкое время", len(result) == 0, f"пар: {len(result)}")

print(f"\nИтог: {'все проверки прошли' if failures == 0 else str(failures) + ' проверок упало'}")
sys.exit(1 if failures else 0)
