#!/usr/bin/env python3
"""Превращает посты ВК в черновики афиши (на модерацию).

    python tools/vk_to_drafts.py                # обработать всё из tools/out/vk/
    python tools/vk_to_drafts.py --dry-run      # только показать, что нашлось
    python tools/vk_to_drafts.py --merge        # добавить в tools/out/drafts.json

Правила отбора намеренно строгие: нужен день и месяц, а также время или цена,
иначе пост считается новостью, а не анонсом.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import re
import sys
from datetime import date, datetime, timedelta, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parent
VK_DIR = ROOT / "out" / "vk"
DRAFTS = ROOT / "out" / "drafts.json"
EVENTS = ROOT.parent / "app" / "data" / "events.json"
TZ = timezone(timedelta(hours=5))

MONTHS = {
    "январ": 1, "феврал": 2, "март": 3, "апрел": 4, "ма": 5, "июн": 6,
    "июл": 7, "август": 8, "сентябр": 9, "октябр": 10, "ноябр": 11, "декабр": 12,
}
MONTH_RE = "|".join(MONTHS)
EVENT_WORDS = re.compile(
    r"концерт|спектакл|выставк|экспозици|вернисаж|фестивал|мастер-класс|экскурси|представлени|"
    r"ярмарк|лекци|встреч|премьер|показ|игров|квест|конкурс",
    re.IGNORECASE,
)

DATE_TEXT = re.compile(rf"(\d{{1,2}})\s*[-–—]?\s*(\d{{1,2}})?\s*({MONTH_RE})[а-яё]*", re.IGNORECASE)
DATE_NUM = re.compile(r"\b(\d{1,2})\.(\d{1,2})(?:\.(\d{2,4}))?\b")
TIME_RE = re.compile(r"\b(\d{1,2})[:.](\d{2})\b")
PRICE_RE = re.compile(r"(\d{2,5})\s*(?:₽|руб|рублей|р\.)", re.IGNORECASE)
FREE_RE = re.compile(r"бесплатн|вход свободн|свободный вход", re.IGNORECASE)
PERIOD_MONTH = re.compile(rf"весь\s+({MONTH_RE})[а-яё]*", re.IGNORECASE)
UNTIL_DAY = re.compile(rf"до\s+(\d{{1,2}})\s+({MONTH_RE})[а-яё]*", re.IGNORECASE)
RANGE_DAY = re.compile(rf"с\s+(\d{{1,2}})\s+по\s+(\d{{1,2}})\s+({MONTH_RE})[а-яё]*", re.IGNORECASE)
ALL_DAY = re.compile(r"весь\s+день|круглый\s+день", re.IGNORECASE)
DAILY = re.compile(r"ежедневно|каждый\s+день|в\s+течение\s+(?:всего\s+)?(?:месяца|недели)", re.IGNORECASE)


def clean(text: str) -> str:
    text = re.sub(r"https?://\S+", "", text)
    text = re.sub(r"#\S+", "", text)
    text = re.sub(r"[ \t]+", " ", text)
    return "\n".join(line.strip() for line in text.splitlines() if line.strip())


def parse_date(text: str, today: date) -> tuple[date, date] | None:
    """Возвращает (начало, конец) — для «12–13 декабря» конец будет 13-м."""
    match = DATE_TEXT.search(text)
    if match:
        first = int(match.group(1))
        second = int(match.group(2)) if match.group(2) else first
        month_word = match.group(3).lower()
        month = next((num for stem, num in MONTHS.items() if month_word.startswith(stem)), None)
        if month:
            year = today.year
            try:
                start = date(year, month, first)
                end = date(year, month, max(second, first))
            except ValueError:
                return None
            if start < today - timedelta(days=2):
                start = date(year + 1, month, first)
                end = date(year + 1, month, max(second, first))
            return start, end

    match = DATE_NUM.search(text)
    if match:
        day, month = int(match.group(1)), int(match.group(2))
        year = today.year
        if match.group(3):
            raw = match.group(3)
            year = int(raw) + (2000 if len(raw) == 2 else 0)
        try:
            start = date(year, month, day)
        except ValueError:
            return None
        if start < today - timedelta(days=2):
            try:
                start = date(year + 1, month, day)
            except ValueError:
                return None
        return start, start

    return None


def month_number(word: str) -> int | None:
    low = word.lower()
    for stem, num in MONTHS.items():
        if low.startswith(stem):
            return num
    return None


def last_day(year: int, month: int) -> date:
    if month == 12:
        return date(year, 12, 31)
    return date(year, month + 1, 1) - timedelta(days=1)


def parse_period(text: str, today: date) -> tuple[date, date] | None:
    """«весь декабрь», «до 31 декабря», «с 1 по 20 декабря» — выставки и кампании."""
    match = RANGE_DAY.search(text)
    if match:
        first, second, word = int(match.group(1)), int(match.group(2)), match.group(3)
        month = month_number(word)
        if month:
            year = today.year
            try:
                start = date(year, month, first)
                end = date(year, month, second)
            except ValueError:
                return None
            if end < start:
                start, end = end, start
            if end < today:
                start = date(year + 1, month, first)
                end = date(year + 1, month, second)
            return start, end

    match = UNTIL_DAY.search(text)
    if match:
        day, word = int(match.group(1)), match.group(2)
        month = month_number(word)
        if month:
            year = today.year
            try:
                end = date(year, month, day)
            except ValueError:
                return None
            if end < today:
                end = date(year + 1, month, day)
            start = today if end >= today else end
            return start, end

    match = PERIOD_MONTH.search(text)
    if match:
        month = month_number(match.group(1))
        if month:
            year = today.year
            if month < today.month:
                year += 1
            start = max(today, date(year, month, 1))
            return start, last_day(year, month)

    return None


def parse_time(text: str) -> tuple[int, int] | None:
    for match in TIME_RE.finditer(text):
        hour, minute = int(match.group(1)), int(match.group(2))
        # часы вне 6..23 — это скорее часть даты или номера, а не время начала
        if 6 <= hour <= 23 and 0 <= minute <= 59:
            return hour, minute
    return None


JUNK_TITLE = re.compile(r"следующий слайд|показать ещё|показать еще|запись закреплена|подписаться|"
                        r"^\d+[\s\d.,:]*$|^[\W_]+$", re.IGNORECASE)


def pick_title(text: str, source_name: str = "") -> str:
    lines = [line.strip("«»\"' —-") for line in text.splitlines() if line.strip()]
    skip_names = {source_name.lower(), "курганский областной дом народного творчества",
                  "курганское областное музейное объединение", "краеведческий музей"}

    def suitable(line: str) -> bool:
        if len(line) < 8 or len(line) > 120:
            return False
        if JUNK_TITLE.search(line):
            return False
        if line.lower() in skip_names:
            return False
        if DATE_TEXT.search(line) or DATE_NUM.search(line) or TIME_RE.search(line):
            return False
        if PRICE_RE.search(line) or FREE_RE.search(line):
            return False
        return True

    # сначала строка с событийным словом — она обычно и есть название
    for line in lines[:8]:
        if suitable(line) and EVENT_WORDS.search(line):
            return line

    for line in lines[:6]:
        if suitable(line):
            return line

    return lines[0][:100] if lines else ""


VENUE_HINTS = [
    ("гулливер", "ven-gulliver"),
    ("филармони", "ven-filarmonia"),
    ("драмтеатр", "ven-drama"),
    ("драматическ", "ven-drama"),
    ("краеведческ", "ven-kraeved"),
    ("художественн", "ven-kohm"),
    ("коднт", "ven-kodnt"),
    ("дом народного творчества", "ven-kodnt"),
    ("гднт", "ven-gdnt"),
    ("городской дом народного творчества", "ven-gdnt"),
    ("свобода", "ven-svoboda"),
    ("гдк", "ven-gdk-gorkogo"),
    ("горького", "ven-gdk-gorkogo"),
    ("гцкид", "ven-gckid"),
    ("дкж", "ven-dkzh"),
    ("ледов", "ven-ledovyi"),
    ("современник", "ven-sovremennik"),
    ("маленький театр", "ven-malenkiy-teatr"),
    ("контекст", "ven-kontekst"),
    ("спутник", "ven-sputnik"),
    ("черёмушк", "ven-cheremushki"),
    ("черемушк", "ven-cheremushki"),
]


def detect_venue(text: str) -> str | None:
    low = text.lower()
    for hint, venue_id in VENUE_HINTS:
        if hint in low:
            return venue_id
    return None


def build_event(post: dict, source: dict, today: date) -> dict | None:
    text = clean(post.get("text") or "")
    if not text:
        return None

    period = parse_period(text, today)
    span = None if period else parse_date(text, today)

    # «ежедневно» без дат — считаем, что событие идёт до конца месяца
    if not period and not span and (ALL_DAY.search(text) or DAILY.search(text)):
        period = (today, last_day(today.year, today.month))

    if span:
        start_day, end_day = span
        period_phrase = False
    elif period:
        start_day, end_day = period
        period_phrase = True
    else:
        return None

    if start_day > today + timedelta(days=180):
        return None

    clock = parse_time(text)
    price_match = PRICE_RE.search(text)
    free = bool(FREE_RE.search(text))

    # без времени событие допустимо, если это период (выставка, кампания) или есть цена
    if not clock and not period_phrase and not price_match and not free:
        return None

    if not EVENT_WORDS.search(text):
        return None

    # без точного времени показываем «в часы работы», а не выдуманные 12:00
    time_note = None
    if clock:
        hour, minute = clock
    elif ALL_DAY.search(text):
        hour, minute = 10, 0
        time_note = 'весь день'
    else:
        hour, minute = 10, 0
        time_note = 'в часы работы'

    date_start = datetime(start_day.year, start_day.month, start_day.day, hour, minute, tzinfo=TZ)

    price = int(price_match.group(1)) if price_match else None
    title = pick_title(text, source.get('name') or '')
    if not title:
        return None

    digest = hashlib.sha1(f"{title}|{date_start.isoformat()}|{source.get('id')}".encode()).hexdigest()[:8]

    return {
        "id": f"ev-vk-{digest}",
        "title": title[:120],
        "genre": None,
        "date_start": date_start.isoformat(),
        "date_end": None if end_day == start_day else datetime(end_day.year, end_day.month, end_day.day, 23, 59, tzinfo=TZ).isoformat(),
        "time_note": time_note,
        "venue_id": detect_venue(text) or source.get("venue_id"),
        "hall": None,
        "price_min": price,
        "price_max": price,
        "is_free": free and price is None,
        "price_text": f"от {price} ₽" if price else ("бесплатно" if free else None),
        "age_limit": None,
        "description": text[:4000],
        "image_url": post.get("image") or None,
        "ticket_url": None,
        "ticket_partner": "ВКонтакте",
        "source": "vk",
        "source_url": post.get("url") or source.get("url"),
        "tags": [],
        "status": "draft",
        "created_at": datetime.now(TZ).isoformat(timespec="seconds"),
    }


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--dry-run", action="store_true")
    ap.add_argument("--merge", action="store_true", help="добавить в tools/out/drafts.json")
    args = ap.parse_args()

    sources = {}
    config = ROOT / "vk_sources.json"
    if config.exists():
        for item in json.loads(config.read_text(encoding="utf-8")).get("sources", []):
            sources[item["id"]] = item

    existing = json.loads(EVENTS.read_text(encoding="utf-8")).get("events", []) if EVENTS.exists() else []
    known = {(e.get("title", "").strip().lower(), (e.get("date_start") or "")[:10]) for e in existing}

    today = datetime.now(TZ).date()
    found = []

    manual_dir = VK_DIR / "manual"
    if manual_dir.exists():
        for path in sorted(manual_dir.glob("*.txt")):
            try:
                text = path.read_text(encoding="utf-8-sig").strip()
            except OSError:
                continue
            if not text:
                continue
            image_path = path.with_suffix(".jpg")
            image = ""
            if image_path.exists():
                image = str(image_path)
            elif path.with_suffix(".png").exists():
                image = str(path.with_suffix(".png"))
            event = build_event({"text": text, "image": image, "url": ""},
                                {"id": "manual", "name": "Ручной ввод", "venue_id": None}, today)
            if not event:
                continue
            key = (event["title"].strip().lower(), event["date_start"][:10])
            if key in known:
                continue
            known.add(key)
            found.append(event)

    inbox = VK_DIR / "inbox.json"
    if inbox.exists():
        try:
            data = json.loads(inbox.read_text(encoding="utf-8"))
            data.setdefault("source", "telegram")
            data.setdefault("name", "Пересланные сообщения")
            sources["telegram"] = data
            for post in data.get("posts") or []:
                event = build_event(post, data, today)
                if not event:
                    continue
                key = (event["title"].strip().lower(), event["date_start"][:10])
                if key in known:
                    continue
                known.add(key)
                found.append(event)
        except (ValueError, OSError):
            pass

    for path in sorted(VK_DIR.glob("*.json")):
        if path.name == "inbox.json":
            continue
        data = json.loads(path.read_text(encoding="utf-8"))
        source = sources.get(data.get("source"), data)
        for post in data.get("posts") or []:
            event = build_event(post, source, today)
            if not event:
                continue
            key = (event["title"].strip().lower(), event["date_start"][:10])
            if key in known:
                continue
            known.add(key)
            found.append(event)

    print(f"найдено анонсов: {len(found)}")
    for event in found:
        print(f"  {event['date_start'][:16].replace('T', ' ')} · {event['title'][:60]} · {event['price_text'] or 'цена не указана'}")

    out = ROOT / "out" / "drafts-vk.json"
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(json.dumps({"generated_at": datetime.now(TZ).isoformat(timespec="seconds"),
                               "count": len(found), "events": found}, ensure_ascii=False, indent=1), encoding="utf-8")
    print(f"сохранено: {out}")

    if args.merge and found:
        current = json.loads(DRAFTS.read_text(encoding="utf-8")) if DRAFTS.exists() else {"events": []}
        mixed = current.get("events") or []
        by_id = {item["id"]: item for item in mixed}
        added = 0
        for event in found:
            if event["id"] not in by_id:
                by_id[event["id"]] = event
                added += 1
        DRAFTS.write_text(json.dumps({"generated_at": datetime.now(TZ).isoformat(timespec="seconds"),
                                      "count": len(by_id), "events": list(by_id.values())},
                                     ensure_ascii=False, indent=1), encoding="utf-8")
        print(f"добавлено в черновики: {added}")

    return 0


if __name__ == "__main__":
    sys.exit(main())
