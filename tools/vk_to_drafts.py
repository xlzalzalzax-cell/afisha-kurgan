#!/usr/bin/env python3
"""Превращает посты ВК в черновики афиши (на модерацию).

    python tools/vk_to_drafts.py                # обработать всё из tools/out/vk/
    python tools/vk_to_drafts.py --dry-run      # только показать, что нашлось
    python tools/vk_to_drafts.py --merge        # добавить в tools/out/drafts.json
    python tools/vk_to_drafts.py --explain      # показать, почему посты отклонены

Правила: нужна дата/период и слово-событие. Время и цена желательны, но если
их нет — черновик всё равно создаётся, с пометкой «время уточняется».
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
DIAGNOSTICS = ROOT / "out" / "vk-diagnostics.json"
STATE = ROOT / "out" / "vk-state.json"
TZ = timezone(timedelta(hours=5))

MONTHS = {
    "январ": 1, "янв": 1, "феврал": 2, "фев": 2, "март": 3, "апрел": 4,
    "апр": 4, "ма": 5, "июн": 6, "июл": 7, "август": 8, "авг": 8,
    "сентябр": 9, "сен": 9, "октябр": 10, "окт": 10, "ноябр": 11, "ноя": 11,
    "декабр": 12, "дек": 12,
}
MONTH_RE = "|".join(sorted(MONTHS, key=len, reverse=True))
EVENT_WORDS = re.compile(
    r"концерт|спектакл|выставк|экспозици|вернисаж|фестивал|мастер-класс|экскурси|"
    r"представлени|ярмарк|лекци|встреч|премьер|показ|игров|квест|конкурс|"
    r"вечеринк|дискотек|шоу|баттл|турнир|кинопоказ|фильм|праздник|вечер|"
    r"программ|ёлочн|елк|флешмоб|перформанс|выступлени|соревновани|чемпионат|"
    r"игротек|анимац|акци|концертн|театральн|цирк|выставок|открытие",
    re.IGNORECASE,
)

DATE_TEXT = re.compile(rf"(\d{{1,2}})\s*(?:[-–—]|и|,)?\s*(\d{{1,2}})?\s*({MONTH_RE})[а-яё]*", re.IGNORECASE)
DATE_NUM = re.compile(r"\b(\d{1,2})\.(\d{1,2})(?:\.(\d{2,4}))?\b")
RANGE_DAY = re.compile(rf"с\s+(\d{{1,2}})\s+по\s+(\d{{1,2}})\s+({MONTH_RE})[а-яё]*", re.IGNORECASE)
CROSS_RANGE = re.compile(
    rf"с\s+(\d{{1,2}})\s+({MONTH_RE})[а-яё]*(?:\s+(\d{{4}}))?\s*(?:по|до)\s+"
    rf"(\d{{1,2}})\s+({MONTH_RE})[а-яё]*(?:\s+(\d{{4}}))?",
    re.IGNORECASE,
)
NUM_RANGE = re.compile(
    r"(\d{1,2})\.(\d{1,2})(?:\.(\d{2,4}))?\s*(?:по|[-–—])\s*(\d{1,2})\.(\d{1,2})(?:\.(\d{2,4}))?"
)
PERIOD_MONTH = re.compile(rf"весь\s+({MONTH_RE})[а-яё]*", re.IGNORECASE)
UNTIL_DAY = re.compile(rf"до\s+(\d{{1,2}})\s+({MONTH_RE})[а-яё]*", re.IGNORECASE)
ALL_DAY = re.compile(r"весь\s+день|круглый\s+день", re.IGNORECASE)
DAILY = re.compile(r"ежедневно|каждый\s+день|в\s+течение\s+(?:всего\s+)?(?:месяца|недели)", re.IGNORECASE)
TIME_RE = re.compile(r"(?<!\d)(\d{1,2})[:.](\d{2})(?!\d)")
TIME_WORD_RE = re.compile(r"(?:начало|старт|в)\s*(?:в\s*)?(\d{1,2})\s*(?:час|ч)\b", re.IGNORECASE)
RELATIVE = re.compile(r"\b(сегодня|завтра|послезавтра)\b", re.IGNORECASE)
WEEKDAY = re.compile(r"\bв\s+(понедельник|вторник|среду|четверг|пятницу|субботу|воскресенье)\b", re.IGNORECASE)
WEEKEND = re.compile(r"на\s+выходн|в\s+выходн|в\s+эти\s+выходные", re.IGNORECASE)
THIS_WEEK = re.compile(r"на\s+этой\s+неделе", re.IGNORECASE)
PRICE_RE = re.compile(r"(\d{2,5})\s*(?:₽|руб|рублей|р\.)", re.IGNORECASE)
FREE_RE = re.compile(r"бесплатн|вход свободн|свободный вход", re.IGNORECASE)
AGE_RE = re.compile(r"(?<!\d)(0|6|12|16|18)\s*\+")


def load_group_age_defaults() -> dict[str, str]:
    path = ROOT / "source_groups.json"
    result: dict[str, str] = {}
    if not path.exists():
        return result
    try:
        groups = json.loads(path.read_text(encoding="utf-8")).get("groups") or []
    except (OSError, ValueError):
        return result
    for group in groups:
        rules = group.get("rules") or {}
        age = (rules.get("default_age_limit") or "").strip()
        if group.get("id") and age:
            result[group["id"]] = age
    return result


GROUP_AGE_DEFAULTS = load_group_age_defaults()


def age_limit_for(text: str, source: dict) -> str:
    match = AGE_RE.search(text or "")
    if match:
        return match.group(1) + "+"
    return GROUP_AGE_DEFAULTS.get(source.get("group_id") or "", "")

WEEKDAYS = {"понедельник": 0, "вторник": 1, "среду": 2, "четверг": 3, "пятницу": 4, "субботу": 5, "воскресенье": 6}
REPORT_RE = re.compile(r"наполнен|наполнилась|открылась|открылся|прош[её]л|прошла|прошли|состоял|подвел[аи]? итог|принял[аи]? участ|получил[аи]? приз|получил[аи]? номинац|наградил|ключевые моменты|собрали для вас важные даты|церемония награждения", re.IGNORECASE)
PROMO_RE = re.compile(r"корпоратив|скидк|распродаж|чёрная пятница|черная пятница|акци[яи]|бонус|кэшбэк|кешбэк|товар|магазин|покупк|доставк|ваканси|трудоустройств|коллекц[ия]|гардероб|обув|одежд|парфюм|витрин|заказ|подборк|подарк|розыгрыш|лотере|приз|пожарн|безопасност|гирлянд", re.IGNORECASE)
STRONG_EVENT_RE = re.compile(r"концерт|спектакл|выставк|фестивал|мастер-класс|экскурси|представлени|ярмарк|лекци|(?<![а-яё])встреч[а-яё]*\b|премьер|(?<![а-яё])показ[а-яё]*\b|квест|баттл|турнир|чемпионат|цирк|театральн|выступлени|проект|открытие", re.IGNORECASE)
GREETING_RE = re.compile(r"поздравляем|с праздником|с днём|спасибо", re.IGNORECASE)
PARTICIPANT_RE = re.compile(r"знакомить вас с участниками|продолжаем знакомить|рассказываем ещё о|сегодня в центре внимания|подробности, участники", re.IGNORECASE)
INVITE_RE = re.compile(r"приглашаем|приглашает|вход свободн|вход по|билет|запис[ьа]|регистрац|начало|старт|состоится|пройдёт|пройдет|ждём|ждем|объявляем|запускает|стартует|участв|выбирайте", re.IGNORECASE)
DIGEST_RE = re.compile(r"важные даты|собрали для вас|календарь|дайджест|афиша на|афиша месяца|афиша декабря|афиша выходных|рубрика|будни краеведческого", re.IGNORECASE)
HEADER_RE = re.compile(r"^\s*(официальное сообщество|действия|запись закреплена|показать ещё|показать еще)\s*$", re.IGNORECASE)
SERVICE_LINE_RE = re.compile(
    r"^(?:показать ещё|показать еще|выбор реакции|отправить реакцию.*|написать комментарий.*|"
    r"прикрепить|добавить эмодзи|воспроизвести|включить звук|следующий слайд|"
    r"нажмите, чтобы развернуть|показать следующие комментарии|\d+/\d+|"
    r"\d+\s*(?:д|ч|мин|сек)\s*назад|сегодня|вчера|сначала интересные.*|пожаловаться|ответить|поделиться)$",
    re.IGNORECASE,
)
COMMENT_START_RE = re.compile(
    r"^(?:сначала интересные|пожаловаться|ответить|поделиться|написать комментарий|"
    r"прикрепить|добавить эмодзи|показать следующие комментарии|отправить реакцию|выбор реакции)",
    re.IGNORECASE,
)
JUNK_TITLE = re.compile(r"следующий слайд|показать ещё|показать еще|запись закреплена|подписаться|"
                        r"^\d+[\s\d.,:]*$|^[\W_]+$|^ещё \d+ автор|^сначала|^\d+\s*(?:д|ч|мин)\s*назад|\bназад$|^телефон|^подробности|^рубрика|^будни|^на ярмарке|^также на ярмарке|^и, конечно|^в программе|^мы с радостью|^от\s+[А-ЯЁа-яё]|^(дорогие друзья|уважаемые|внимание|приглашаем)\b", re.IGNORECASE)


def clean(text: str, source_name: str = "") -> str:
    text = re.sub(r"https?://\S+", "", text)
    text = re.sub(r"#\S+", "", text)
    text = re.sub(r"[ \t]+", " ", text)
    noise = {
        "действия", "официальное сообщество", "запись закреплена",
        "показать ещё", "показать еще", "выбор реакции",
        "написать комментарий...", "отправить реакцию «лайк»",
        "курганский областной дом народного творчества",
        "курганское областное музейное объединение",
        "краеведческий музей", "свобода", "кц черемушки", "кц «черемушки»",
        "мбУ культурно-досуговый центр", "цкид современник", "цкид «современник»",
    }
    source_norm = re.sub(r"[^a-zа-яё0-9]+", "", source_name.lower())
    lines = [line.strip() for line in text.splitlines() if line.strip()]
    result = []
    for index, line in enumerate(lines):
        low = line.lower()
        if low in noise:
            continue
        if COMMENT_START_RE.match(line):
            break
        if SERVICE_LINE_RE.match(line):
            continue
        if 'qtickets' in low or '.events/' in low or '.ru/' in low or '.com/' in low:
            continue
        if index < 3:
            line_norm = re.sub(r"[^a-zа-яё0-9]+", "", low)
            if line_norm in {re.sub(r"[^a-zа-яё0-9]+", "", n) for n in noise}:
                continue
            if source_norm and source_norm in line_norm and len(line) < 90:
                continue
        result.append(line)
    return "\n".join(result)


def month_number(word: str) -> int | None:
    low = word.lower()
    for stem, num in sorted(MONTHS.items(), key=lambda kv: -len(kv[0])):
        if low.startswith(stem):
            return num
    return None


def resolve_date(year: int, month: int, day: int, today: date, allow_next_year: bool = True) -> date | None:
    try:
        candidate = date(year, month, day)
    except ValueError:
        return None
    if candidate >= today:
        return candidate
    if not allow_next_year:
        return None
    try:
        nxt = date(year + 1, month, day)
    except ValueError:
        return None
    if 0 <= (nxt - today).days <= 180:
        return nxt
    return None


def yesterday_range(today: date, days: int) -> tuple[date, date]:
    return today, today + timedelta(days=days)


def parse_date(text: str, today: date) -> tuple[date, date] | None:
    """Возвращает (начало, конец) для даты или диапазона дат."""
    match = CROSS_RANGE.search(text)
    if match:
        d1, m1, y1, d2, m2, y2 = match.groups()
        month1, month2 = month_number(m1), month_number(m2)
        if month1 and month2:
            year1 = int(y1) if y1 else today.year
            year2 = int(y2) if y2 else year1
            start = resolve_date(year1, month1, int(d1), today)
            end = resolve_date(year2, month2, int(d2), today)
            if not start:
                try:
                    raw_start = date(year1, month1, int(d1))
                except ValueError:
                    raw_start = None
                if raw_start and raw_start < today and end and end >= today:
                    start = raw_start
            if start and end:
                if end < start:
                    end = resolve_date(year2 + 1, month2, int(d2), today, allow_next_year=False)
                if end and end >= start:
                    return start, end

    match = NUM_RANGE.search(text)
    if match:
        d1, m1, y1, d2, m2, y2 = match.groups()
        try:
            year1 = int(y1) if y1 else today.year
            year2 = int(y2) if y2 else year1
            if y1 and len(y1) == 2:
                year1 += 2000
            if y2 and len(y2) == 2:
                year2 += 2000
            start = resolve_date(year1, int(m1), int(d1), today)
            end = resolve_date(year2, int(m2), int(d2), today)
            if not start:
                raw_start = date(year1, int(m1), int(d1))
                if raw_start < today and end and end >= today:
                    start = raw_start
            if start and end:
                if end < start:
                    end = resolve_date(year2 + 1, int(m2), int(d2), today, allow_next_year=False)
                if end and end >= start:
                    return start, end
        except ValueError:
            pass

    match = DATE_TEXT.search(text)
    if match:
        first, second, month_word = int(match.group(1)), match.group(2), match.group(3)
        month = month_number(month_word)
        if month:
            start = resolve_date(today.year, month, first, today)
            if start:
                end = resolve_date(start.year, month, int(second) if second else first, today, allow_next_year=False)
                if end and end >= start:
                    return start, end
            return None

    match = DATE_NUM.search(text)
    if match:
        day, month = int(match.group(1)), int(match.group(2))
        year = int(match.group(3)) if match.group(3) else today.year
        if match.group(3) and len(match.group(3)) == 2:
            year += 2000
        start = resolve_date(year, month, day, today, allow_next_year=not bool(match.group(3)))
        return (start, start) if start else None

    match = RELATIVE.search(text)
    if match:
        word = match.group(1).lower()
        shift = {"сегодня": 0, "завтра": 1, "послезавтра": 2}[word]
        day = today + timedelta(days=shift)
        return day, day

    match = WEEKDAY.search(text)
    if match:
        target = WEEKDAYS[match.group(1).lower()]
        days_ahead = (target - today.weekday()) % 7
        day = today + timedelta(days=days_ahead)
        if days_ahead == 0:
            # «в субботу» в субботу — считаем сегодняшним днём
            pass
        return day, day

    if WEEKEND.search(text):
        sat = today + timedelta(days=(5 - today.weekday()) % 7)
        if sat < today:
            sat += timedelta(days=7)
        sun = sat + timedelta(days=1)
        return sat, sun

    if THIS_WEEK.search(text):
        return today, today + timedelta(days=(6 - today.weekday()) % 7)

    return None


def parse_period(text: str, today: date) -> tuple[date, date] | None:
    match = RANGE_DAY.search(text)
    if match:
        first, second, word = int(match.group(1)), int(match.group(2)), match.group(3)
        month = month_number(word)
        if month:
            try:
                start = date(today.year, month, first)
                end = date(today.year, month, second)
            except ValueError:
                return None
            if end < today:
                try:
                    start = date(today.year + 1, month, first)
                    end = date(today.year + 1, month, second)
                except ValueError:
                    return None
            if end >= start and (end - today).days <= 180:
                return start, end

    match = UNTIL_DAY.search(text)
    if match:
        day, word = int(match.group(1)), match.group(2)
        month = month_number(word)
        if month:
            end = resolve_date(today.year, month, day, today)
            if end and (end - today).days <= 180:
                return today, end

    match = PERIOD_MONTH.search(text)
    if match:
        month = month_number(match.group(1))
        if month:
            year = today.year
            first = date(year, month, 1)
            start = max(today, first)
            if start < today:
                first = date(year + 1, month, 1)
                start = first
            nxt_month = date(start.year + (1 if start.month == 12 else 0),
                             (start.month % 12) + 1, 1)
            end = nxt_month - timedelta(days=1)
            if (start - today).days <= 180:
                return start, end

    return None


def parse_time(text: str) -> tuple[int, int] | None:
    for match in TIME_RE.finditer(text):
        hour, minute = int(match.group(1)), int(match.group(2))
        if 6 <= hour <= 23 and 0 <= minute <= 59:
            return hour, minute
    match = TIME_WORD_RE.search(text)
    if match:
        hour = int(match.group(1))
        if 6 <= hour <= 23:
            return hour, 0
    return None


QUOTE_TITLE_RE = re.compile(
    r"[«\"„]([^«»\"„“”\n]{3,110})[»\"“”]|[«\"„]([^«»\"„“”\n]{3,80}?[?!])(?=\s|—|–|-)"
)
BAD_TITLE_RE = re.compile(
    r"^(?:трц|тц|кц|дк|мбу|гбу|гку)\b|^(?:тюменский театр|покажет|ждём вас|ждем вас|приглашаем|приходите|в программе|вас ждут|что вас ждёт|что вас ждет|"
    r"мы |сегодня|в эту|в эти|дорогие|уважаемые|спасибо|поздравляем|телефон|подробности|следующий|"
    r"показать|1 этаж|2 этаж|центральный|адрес|место|начало|цена|вход|билет|только по|по предварительной|"
    r"бронируй|собирай|выбирай|узнать|описание|программа|всё для|все для)\b",
    re.IGNORECASE,
)
PERFORMER_BEFORE_RE = re.compile(
    r"(?:групп|ансамбл|театр|студи|коллектив|шоу-балет|балет|оркестр|исполнител|ведущ|солист)[а-яё]*\s*[«\"„]?\s*$",
    re.IGNORECASE,
)
VENUE_BEFORE_RE = re.compile(
    r"(?:трц|тц|ул\.?|улица|адрес|площадь|парк|клуб|бар|музей|центр|дк|кц)\s*[«\"„]?\s*$",
    re.IGNORECASE,
)

def finalize_title(value: str) -> str:
    value = (value or "").strip(" .,!;")
    if len(value) >= 2 and ((value[0] == "«" and value[-1] == "»") or (value[0] == "\"" and value[-1] == "\"")):
        value = value[1:-1].strip()
    return value[:120]

def pick_title(text: str, source_name: str = "") -> str:
    raw_lines = []
    for line in text.splitlines():
        line = line.strip(" —-•")
        if not line:
            continue
        line = re.sub(r"^(?:внимание|важно|друзья|дорогие друзья|уважаемые коллеги)[!:.,—\s]+", "", line, flags=re.IGNORECASE)
        if line:
            raw_lines.append(line)
    skip_names = {source_name.lower(), "курганский областной дом народного творчества",
                  "курганское областное музейное объединение", "краеведческий музей"}
    source_norm = re.sub(r"[^a-zа-яё0-9]+", "", source_name.lower())

    def base_suitable(line: str) -> bool:
        low = line.lower()
        if len(line) < 4 or len(line) > 140:
            return False
        if line.endswith(":"):
            return False
        if JUNK_TITLE.search(line) or BAD_TITLE_RE.search(line):
            return False
        if low in skip_names:
            return False
        if re.search(r"^(?:спасибо|поздравляем|с праздником|с днём|дорогие|уважаемые|внимание)\b", line, re.IGNORECASE):
            return False
        if re.search(r"(?:телефон|тел\.|контакт|запись по|адрес|место:|цена:|вход:|билеты по)", low):
            return False
        return True

    def line_suitable(line: str) -> bool:
        if not base_suitable(line):
            return False
        if DATE_TEXT.search(line) or DATE_NUM.search(line) or TIME_RE.search(line):
            return False
        if PRICE_RE.search(line) or FREE_RE.search(line):
            return False
        return True

    # 1) Название в кавычках рядом со словом-событием.
    quote_candidates = []
    line_candidates = []
    for index, line in enumerate(raw_lines[:14]):
        line_has_title_quote = bool(QUOTE_TITLE_RE.search(line))
        if (line_has_title_quote and len(line) <= 110
                and re.match(r"^(конкурс|выставк|концерт|спектакл|фестивал|ярмарк|праздник|вечер|показ|встреч|мастер-класс)", line, re.IGNORECASE)):
            line_candidates.append((8 + max(0, 6 - index * 0.6), line))
        for match in QUOTE_TITLE_RE.finditer(line):
            quote = (match.group(1) or match.group(2) or "").strip(" .,!;")
            before = line[:match.start()]
            if len(quote) < 4:
                continue
            if PERFORMER_BEFORE_RE.search(before[-60:]) or VENUE_BEFORE_RE.search(before[-60:]):
                continue
            quote_norm = re.sub(r"[^a-zа-яё0-9]+", "", quote.lower())
            if source_norm and quote_norm == source_norm:
                continue
            context = line[max(0, match.start() - 100):match.end() + 60]
            if not EVENT_WORDS.search(context):
                continue
            score = 6 if STRONG_EVENT_RE.search(context) else 3
            score += max(0, 6 - index * 0.6)
            if quote in line_candidates:
                continue
            quote_candidates.append((score, quote))
        if line_suitable(line) and not QUOTE_TITLE_RE.search(line):
            score = 5 if STRONG_EVENT_RE.search(line) else (2 if EVENT_WORDS.search(line) else 0)
            score += max(0, 6 - index * 0.6)
            line_candidates.append((score, line))

    all_candidates = quote_candidates + line_candidates
    if all_candidates:
        all_candidates.sort(key=lambda x: x[0], reverse=True)
        return finalize_title(all_candidates[0][1])

    # 2) Строка, где название вместе с типом события в кавычках («Краски» и т.п.).
    for index, line in enumerate(raw_lines[:12]):
        if not base_suitable(line):
            continue
        if PRICE_RE.search(line) or DATE_TEXT.search(line) or DATE_NUM.search(line) or TIME_RE.search(line):
            continue
        if QUOTE_TITLE_RE.search(line) and EVENT_WORDS.search(line):
            return finalize_title(line)

    for line in raw_lines[:8]:
        if base_suitable(line) and EVENT_WORDS.search(line):
            return finalize_title(line)
    for line in raw_lines[:6]:
        if line_suitable(line):
            return finalize_title(line)
    return finalize_title(raw_lines[0])[:100] if raw_lines else ""

    lines = [line.strip("«»\"' —-•") for line in text.splitlines() if line.strip()]
    skip_names = {source_name.lower(), "курганский областной дом народного творчества",
                  "курганское областное музейное объединение", "краеведческий музей"}
    source_norm = re.sub(r"[^a-zа-яё0-9]+", "", source_name.lower())

    def suitable(line: str) -> bool:
        if len(line) < 8 or len(line) > 120:
            return False
        if line.endswith(":"):
            return False
        if JUNK_TITLE.search(line):
            return False
        if line.lower() in skip_names:
            return False
        if DATE_TEXT.search(line) or DATE_NUM.search(line) or TIME_RE.search(line):
            return False
        if PRICE_RE.search(line) or FREE_RE.search(line):
            return False
        if re.search(r"^(спасибо|поздравляем|с праздником|с днём|дорогие|уважаемые|внимание)\b", line, re.IGNORECASE):
            return False
        return True

    candidates = [line for line in lines[:10] if suitable(line)]
    for line in candidates:
        if STRONG_EVENT_RE.search(line):
            return line
    for line in candidates:
        if EVENT_WORDS.search(line):
            return line
    for line in candidates[:6]:
        return line
    return lines[0][:100] if lines else ""


ADDRESS_HINTS = [
    ("гоголя, 30", "ven-kodnt"),
    ("гоголя 30", "ven-kodnt"),
    ("дзержинского, 1", "ven-gdk-gorkogo"),
    ("дзержинского 1", "ven-gdk-gorkogo"),
    ("куйбышева, 59", "ven-museum-history"),
    ("куйбышева 59", "ven-museum-history"),
    ("куйбышева, 19", "ven-kyukhelbekera"),
    ("куйбышева 19", "ven-kyukhelbekera"),
    ("климова, 80", "ven-decembrists"),
    ("климова 80", "ven-decembrists"),
    ("карбышева, 12", "ven-ryabkovo-elka"),
    ("карбышева 12", "ven-ryabkovo-elka"),
    ("пушкина, 137", "ven-kraeved"),
    ("пушкина 137", "ven-kraeved"),
    ("максима горького, 129", "ven-kohm"),
    ("гоголя, 127", "ven-kohm"),
]

VENUE_HINTS = [
    ("ultra cinema", "ven-ultra-cinema"),
    ("ультра синема", "ven-ultra-cinema"),
    ("кинотеатр россия", "ven-cinema-rossiya"),
    ("кинотеатр «россия»", "ven-cinema-rossiya"),
    ("купол", "ven-cinema-rio"),
    ("ели-пели", "ven-karaoke-eli-peli"),
    ("боулинг", "ven-rio-bowling"),
    ("троицкая площадь", "ven-troitskaya"),
    ("площадь им. ленина", "ven-lenin-square"),
    ("площадь имени ленина", "ven-lenin-square"),
    ("площадь ленина", "ven-lenin-square"),
    ("гипер сити", "ven-hypercity"),
    ("гиперсити", "ven-hypercity"),
    ("замания", "ven-hypercity"),
    ("гулливер", "ven-gulliver"),
    ("музей истории города кургана", "ven-museum-history"),
    ("усадьба деда мороза", "ven-museum-history"),
    ("кюхельбекер", "ven-kyukhelbekera"),
    ("дом-музей декабристов", "ven-decembrists"),
    ("рябково", "ven-ryabkovo-elka"),
    ("филармони", "ven-filarmonia"),
    ("драмтеатр", "ven-drama"),
    ("драматическ", "ven-drama"),
    ("художественн", "ven-kohm"),
    ("коднт", "ven-kodnt"),
    ("дом народного творчества", "ven-kodnt"),
    ("краеведческ", "ven-kraeved"),
    ("гднт", "ven-gdnt"),
    ("городской дом народного творчества", "ven-gdnt"),
    ("свобода", "ven-svoboda"),
    ("гдк", "ven-gdk-gorkogo"),
    ("горького", "ven-gdk-gorkogo"),
    ("гцкид", "ven-gckid"),
    ("дкж", "ven-dkzh"),
    ("дворец культуры железнодорожников", "ven-dkzh"),
    ("дк железнодорожников", "ven-dkzh"),
    ("дворец культуры машиностроителей", "ven-dkm"),
    ("дк машиностроителей", "ven-dkm"),
    ("дкм", "ven-dkm"),
    ("кинотеатр «пушка»", "ven-cinema-pushka"),
    ("кинотеатр пушка", "ven-cinema-pushka"),
    ("клумба синема", "ven-cinema-klumba"),
    ("кинотеатр «клумба»", "ven-cinema-klumba"),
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
    for hint, venue_id in ADDRESS_HINTS:
        if hint in low:
            return venue_id
    for hint, venue_id in VENUE_HINTS:
        if hint in low:
            return venue_id
    return None


def normalize_words(value: str) -> set[str]:
    return {w for w in re.findall(r"[а-яёa-z0-9]{3,}", (value or "").lower()) if w not in {"это", "для", "как", "или", "при", "все", "вас", "ваш", "вам", "нам", "его", "она", "они", "этот", "этой", "этом"}}

def closest_text_title(image_title: str, post_text: str) -> str:
    """Находит в тексте строку, которая исправляет OCR-название с картинки."""
    wanted = normalize_words(image_title)
    if not wanted or not post_text:
        return ""
    best, best_score = "", 0.0
    for line in post_text.splitlines():
        line = line.strip(" «»\"' —-•")
        if len(line) < 8 or len(line) > 140:
            continue
        if line.endswith(":") or DATE_TEXT.search(line) or TIME_RE.search(line):
            continue
        words = normalize_words(line)
        if not words:
            continue
        score = len(wanted & words) / max(1, len(wanted))
        if STRONG_EVENT_RE.search(line):
            score += 0.15
        if score > best_score:
            best, best_score = line, score
    return best if best_score >= 0.35 else ""

def title_from_image(ocr_text: str, post_text: str, source_name: str) -> tuple[str, str, bool]:
    """Название с картинки + сверка/исправление по тексту поста."""
    image_title = pick_title(ocr_text, source_name) if ocr_text.strip() else ""
    text_title = pick_title(post_text, source_name) if post_text.strip() else ""
    if not image_title:
        return text_title, "text", False
    if re.match(r"^\s*(1\s*этаж|атриум|телефон|вход|билет|стоимость|место|адрес|\d+\s*этаж)", image_title, re.IGNORECASE):
        return (text_title or image_title), "text", False
    a = normalize_words(image_title)
    b = normalize_words(post_text)
    overlap = len(a & b) / max(1, len(a))
    verified = overlap >= 0.5
    if verified:
        corrected = closest_text_title(image_title, post_text)
        if corrected:
            return corrected, "text", True
        if text_title:
            return text_title, "text", True
        return image_title, "image", True
    if text_title:
        c = normalize_words(text_title)
        if c and len(a & c) / max(1, len(a)) >= 0.5:
            return text_title, "text", True
    return (text_title or image_title), "text", False

def image_has_event(post: dict, today: date) -> tuple[bool, str]:
    """На картинке должно быть название/дата/время мероприятия, а не просто реклама."""
    ocr = clean(post.get("ocr_text") or "")
    text = clean(post.get("text") or "")
    if not ocr:
        # OCR не прочитал картинку — это ошибка чтения, а не отсутствие события.
        if STRONG_EVENT_RE.search(text) and (parse_date(text, today) or parse_period(text, today)):
            return True, "OCR не прочитал картинку — проверено по тексту"
        return False, "на картинке нет распознанного текста, в тексте нет события"
    if not EVENT_WORDS.search(ocr):
        return False, "на картинке нет названия мероприятия"
    numeric_dates = set(re.findall(r"\b\d{1,2}[./]\d{1,2}\b", ocr))
    if len(numeric_dates) >= 4 or ("афиша" in ocr.lower() and len(numeric_dates) >= 3):
        return False, "на картинке общая афиша — нужны отдельные посты"
    return True, ""

def build_description(text: str, title: str, limit: int = 12000) -> str:
    """Берём тело анонса, убираем шапку, название, служебные строки и комментарии."""
    lines = [line.strip() for line in (text or "").splitlines() if line.strip()]
    title_norm = re.sub(r"[^a-zа-яё0-9]+", "", (title or "").lower())
    result = []
    for line in lines:
        norm = re.sub(r"[^a-zа-яё0-9]+", "", line.lower())
        if title_norm and norm and (norm == title_norm or (line.lower().startswith(title.lower()) and len(line) <= len(title) + 25)):
            continue
        result.append(line)
    body = "\n\n".join(result).strip()
    if len(body) <= limit:
        return body
    cut = body[:limit]
    for i in range(len(cut) - 1, max(0, len(cut) - 800), -1):
        if cut[i] in ".!?…" and (i + 1 == len(cut) or cut[i + 1].isspace()):
            return cut[:i + 1].strip() + "…"
    return cut.rsplit(" ", 1)[0].strip() + "…"

def clean_event_title(value: str) -> str:
    title = (value or "").strip()
    title = re.sub(r"^\d{1,2}\.\d{1,2}\s*\|\s*", "", title)
    title = re.sub(r"\s*,?\s*\d{1,2}\s+(?:янв|фев|мар|апр|ма[йя]|июн|июл|авг|сен|окт|ноя|дек)[а-яё]*\s*,?\s*\d{1,2}:\d{2}.*$", "", title, flags=re.IGNORECASE)
    title = re.sub(r"\s*\|\s*Курган.*$", "", title, flags=re.IGNORECASE)
    return title.strip(" ,")


def build_event_detailed(post: dict, source: dict, today: date) -> tuple[dict | None, str]:
    source_name = source.get("name") or ""
    post_text = clean(post.get("text") or "", source_name)
    ocr_text = clean(post.get("ocr_text") or "", source_name)
    eventish = bool(post.get("event_id") or post.get("event_title"))
    gate_ok, gate_reason = image_has_event(post, today)
    if not gate_ok and not eventish:
        return None, gate_reason
    text = (post_text + "\n" + ocr_text).strip()
    if not text:
        return None, "пустой текст"

    event_dt = None
    if post.get("event_start"):
        try:
            event_dt = datetime.fromisoformat(str(post["event_start"]).replace("Z", "+00:00")).astimezone(TZ)
            span = (event_dt.date(), event_dt.date())
            period = None
        except ValueError:
            span = parse_date(text, today)
            period = None
    else:
        period = parse_period(text, today)
        span = None if period else parse_date(text, today)

    if not period and not span and (ALL_DAY.search(text) or DAILY.search(text)):
        period = (today, today + timedelta(days=31))

    if span:
        start_day, end_day = span
        period_phrase = False
    elif period:
        start_day, end_day = period
        period_phrase = True
    else:
        return None, "нет даты или периода"

    if start_day > today + timedelta(days=180):
        return None, "дата дальше 180 дней"

    clock = parse_time(text)
    price_match = PRICE_RE.search(text)
    free = bool(FREE_RE.search(text))

    if not eventish and not EVENT_WORDS.search(text):
        return None, "нет ключевого слова события"

    if not eventish and REPORT_RE.search(text):
        return None, "новостной отчёт, а не анонс"

    if not eventish and DIGEST_RE.search(text):
        return None, "общая афиша или подборка, а не отдельное событие"

    if not eventish and PARTICIPANT_RE.search(text):
        return None, "пост об участнике или подробностях, а не отдельное событие"

    strong = bool(STRONG_EVENT_RE.search(text))
    promo = bool(PROMO_RE.search(text))
    greeting = bool(GREETING_RE.search(text))
    invite = bool(INVITE_RE.search(text))
    detected_venue = detect_venue(text)
    context = bool(clock or price_match or free or invite or detected_venue)
    if not eventish and greeting and not invite:
        return None, "поздравление, а не анонс"
    if not eventish and promo and not strong:
        return None, "реклама или памятка, а не анонс"
    if not eventish and promo and not invite:
        return None, "рекламный анонс без приглашения"
    if not eventish and not strong:
        if not context:
            return None, "слабое слово события без подтверждения"
        if promo:
            return None, "реклама или памятка, а не анонс"

    if event_dt:
        hour, minute = event_dt.hour, event_dt.minute
        time_note = None
    elif clock:
        hour, minute = clock
        time_note = None
    elif ALL_DAY.search(text):
        hour, minute = 10, 0
        time_note = "весь день"
    elif period_phrase:
        hour, minute = 10, 0
        time_note = "в часы работы"
    else:
        hour, minute = 10, 0
        time_note = "время уточняется"

    date_start = datetime(start_day.year, start_day.month, start_day.day, hour, minute, tzinfo=TZ)
    price = int(price_match.group(1)) if price_match else None
    if post.get("event_title"):
        title, title_source, title_verified = clean_event_title(post["event_title"]), "event", True
    else:
        title, title_source, title_verified = title_from_image(ocr_text, post_text, source_name)
    if not title:
        return None, "не удалось выделить название"

    digest = hashlib.sha1(f"{title}|{date_start.isoformat()}|{source.get('id')}".encode()).hexdigest()[:8]
    venue_id = detect_venue(text) or source.get("venue_id")
    age_limit = age_limit_for(text, source)
    record = {
        "id": f"ev-vk-{digest}",
        "title": title[:120],
        "title_source": title_source,
        "title_verified": title_verified,
        "genre": None,
        "date_start": date_start.isoformat(),
        "date_end": None if end_day == start_day else datetime(end_day.year, end_day.month, end_day.day, 23, 59, tzinfo=TZ).isoformat(),
        "time_note": time_note,
        "venue_id": venue_id,
        "hall": None,
        "price_min": price,
        "price_max": price,
        "is_free": free and price is None,
        "price_text": f"от {price} ₽" if price else ("бесплатно" if free else None),
        "age_limit": age_limit or None,
        "description": build_description(post_text or ocr_text, title),
        "image_url": post.get("image") or None,
        "ticket_url": None,
        "ticket_partner": "ВКонтакте",
        "source": "vk",
        "source_url": post.get("url") or source.get("url"),
        "tags": [],
        "status": "draft",
        "created_at": datetime.now(TZ).isoformat(timespec="seconds"),
    }
    return record, ""


def build_event(post: dict, source: dict, today: date) -> dict | None:
    return build_event_detailed(post, source, today)[0]


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--dry-run", action="store_true")
    ap.add_argument("--merge", action="store_true", help="добавить в tools/out/drafts.json")
    ap.add_argument("--explain", action="store_true", help="показать причины отклонения постов")
    ap.add_argument("--ignore-state", action="store_true", help="проверить все посты, не глядя на чекпойнт")
    args = ap.parse_args()

    sources = {}
    config = ROOT / "vk_sources.json"
    if config.exists():
        for item in json.loads(config.read_text(encoding="utf-8")).get("sources", []):
            sources[item["id"]] = item

    existing = json.loads(EVENTS.read_text(encoding="utf-8")).get("events", []) if EVENTS.exists() else []
    known = {(e.get("title", "").strip().lower(), (e.get("date_start") or "")[:10]) for e in existing}

    today = datetime.now(TZ).date()
    now_iso = datetime.now(TZ).isoformat(timespec="seconds")
    state = {}
    if STATE.exists():
        try:
            state = json.loads(STATE.read_text(encoding="utf-8"))
        except Exception:
            state = {}
    last_run = None
    if state.get("last_run"):
        try:
            last_run = datetime.fromisoformat(state["last_run"])
        except Exception:
            last_run = None
    seen = {sid: dict((entry or {}).get("seen") or {}) for sid, entry in state.get("sources", {}).items()}
    processed_now: dict[str, set] = {}

    def post_key(post: dict) -> str:
        return str(post.get("url") or "")[:300] or str(abs(hash(post.get("text") or "")))

    def should_process(source_id: str, post: dict) -> bool:
        if args.ignore_state or last_run is None:
            return True
        prev = seen.get(source_id, {}).get(post_key(post))
        if not prev:
            return True
        try:
            return datetime.fromisoformat(prev) >= last_run - timedelta(days=1)
        except Exception:
            return True

    found: list[dict] = []
    diagnostics: list[dict] = []
    reasons: dict[str, int] = {}
    accepted = 0

    def process(post: dict, source: dict) -> None:
        nonlocal accepted
        source_id = str(source.get("id") or "unknown")
        if not should_process(source_id, post):
            return
        processed_now.setdefault(source_id, set()).add(post_key(post))
        event, reason = build_event_detailed(post, source, today)
        if not event:
            diagnostics.append({"source": source.get("id"), "url": post.get("url"),
                                "text": (post.get("text") or "")[:180], "reason": reason})
            reasons[reason] = reasons.get(reason, 0) + 1
            return
        key = (event["title"].strip().lower(), event["date_start"][:10])
        if key in known:
            diagnostics.append({"source": source.get("id"), "url": post.get("url"),
                                "title": event["title"], "reason": "уже есть в афише"})
            reasons["уже есть в афише"] = reasons.get("уже есть в афише", 0) + 1
            return
        known.add(key)
        found.append(event)
        accepted += 1

    manual_dir = VK_DIR / "manual"
    if manual_dir.exists():
        for path in sorted(manual_dir.glob("*.txt")):
            try:
                text = path.read_text(encoding="utf-8-sig").strip()
            except OSError:
                continue
            if not text:
                continue
            image = ""
            if path.with_suffix(".jpg").exists():
                image = str(path.with_suffix(".jpg"))
            elif path.with_suffix(".png").exists():
                image = str(path.with_suffix(".png"))
            process({"text": text, "image": image, "url": ""},
                    {"id": "manual", "name": "Ручной ввод", "venue_id": None})

    inbox = VK_DIR / "inbox.json"
    if inbox.exists():
        try:
            data = json.loads(inbox.read_text(encoding="utf-8"))
            data.setdefault("source", "telegram")
            data.setdefault("name", "Пересланные сообщения")
            for post in data.get("posts") or []:
                process(post, data)
        except (ValueError, OSError):
            pass

    for path in sorted(VK_DIR.glob("*.json")):
        if path.name == "inbox.json" or path.name.endswith("_deep.json"):
            continue
        try:
            data = json.loads(path.read_text(encoding="utf-8"))
        except (ValueError, OSError):
            continue
        source = sources.get(data.get("source"), data)
        for post in data.get("posts") or []:
            process(post, source)

    print(f"найдено анонсов: {accepted}")
    for event in found:
        print(f"  {event['date_start'][:16].replace('T', ' ')} · {event['title'][:60]} · {event['price_text'] or 'цена не указана'}")
    print("отклонено: " + (", ".join(f"{k} — {v}" for k, v in sorted(reasons.items(), key=lambda kv: -kv[1])) or "0"))

    if args.explain:
        for item in diagnostics[:80]:
            print(f"  ✗ {item.get('source')} · {item.get('reason')} · {item.get('title') or item.get('text', '')[:90]} · {item.get('url', '')}")
        print(f"  всего отклонено: {len(diagnostics)}")

    out = ROOT / "out" / "drafts-vk.json"
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(json.dumps({"generated_at": datetime.now(TZ).isoformat(timespec="seconds"),
                               "count": len(found), "events": found}, ensure_ascii=False, indent=1), encoding="utf-8")
    DIAGNOSTICS.write_text(json.dumps({"generated_at": datetime.now(TZ).isoformat(timespec="seconds"),
                                       "accepted": accepted, "rejected": len(diagnostics),
                                       "reasons": reasons, "items": diagnostics}, ensure_ascii=False, indent=1),
                           encoding="utf-8")
    for source_id, keys in processed_now.items():
        seen.setdefault(source_id, {})
        for key in keys:
            seen[source_id][key] = now_iso
    state = {"last_run": now_iso,
             "sources": {sid: {"seen": entries} for sid, entries in seen.items()}}
    STATE.write_text(json.dumps(state, ensure_ascii=False, indent=1), encoding="utf-8")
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
