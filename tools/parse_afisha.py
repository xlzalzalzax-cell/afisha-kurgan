#!/usr/bin/env python3
"""Парсер афиш Кургана (КТКО: филармония, драма, куклы).

Пишет только черновики (status=draft) в tools/out/drafts.json.
Публикация — отдельным шагом через tools/admin.py после ручной проверки.

Запуск:
    python tools/parse_afisha.py            # все источники
    python tools/parse_afisha.py --only filarmonia --debug
"""

from __future__ import annotations

import argparse
import hashlib
import json
import re
import sys
import urllib.parse
import urllib.request
from dataclasses import dataclass, field, asdict
from datetime import datetime, timezone, timedelta
from pathlib import Path

from lxml import html as lxml_html

ROOT = Path(__file__).resolve().parent
RAW = ROOT / "raw"
OUT = ROOT / "out"
PROJECT = ROOT.parent

UA = "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AfishaKurganMVP/0.1 (+https://example.local)"
TZ_LOCAL = timezone(timedelta(hours=5))  # Asia/Yekaterinburg

VENUES = json.loads((PROJECT / "app" / "data" / "venues.json").read_text(encoding="utf-8"))


@dataclass
class Source:
    key: str
    venue_id: str
    url: str
    label: str
    card_class: str = "afisha_item"
    enabled: bool = True
    # название площадки на сайте может не совпадать с нашей записью
    venue_aliases: tuple[str, ...] = field(default_factory=tuple)


SOURCES = [
    Source(
        key="filarmonia",
        venue_id="ven-filarmonia",
        url="https://filarmonia.ktko45.ru/klassika/?month=%s",
        label="Курганская филармония",
        venue_aliases=("Курганская филармония", "Филармония"),
    ),
    Source(
        key="drama",
        venue_id="ven-drama",
        url="https://drama.ktko45.ru/playbill/?month=%s",
        label="Курганский театр драмы",
        venue_aliases=("Курганский театр драмы", "Театр драмы", "Драматический театр"),
    ),
    Source(
        key="gulliver",
        venue_id="ven-gulliver",
        url="https://gulliver.ktko45.ru/playbill/?month=%s",
        label="Театр кукол «Гулливер»",
        venue_aliases=("Театр кукол", "Курганский театр кукол", "Гулливер"),
        # афиша /repertuar/ подгружается скриптом, дат в HTML нет.
        # Нужен либо их API, либо headless-браузер — пока площадка живёт без событий.
        enabled=False,
    ),
]

MONTHS = {
    "декабрь": 12, "январь": 1, "февраль": 2, "март": 3, "апрель": 4,
    "май": 5, "июнь": 6, "июль": 7, "август": 8, "сентябрь": 9,
    "октябрь": 10, "ноябрь": 11,
}


def log(msg: str) -> None:
    print(msg, flush=True)


def fetch(url: str, cache_name: str, use_cache: bool = False) -> str:
    path = RAW / cache_name
    if use_cache and path.exists():
        log(f"  cache: {cache_name}")
        return path.read_text(encoding="utf-8")
    req = urllib.request.Request(url, headers={"User-Agent": UA})
    raw = urllib.request.urlopen(req, timeout=45).read()
    text = raw.decode("utf-8", "replace")
    RAW.mkdir(parents=True, exist_ok=True)
    path.write_text(text, encoding="utf-8")
    log(f"  fetched: {url} -> {cache_name} ({len(text)} chars)")
    return text


def text_of(node) -> str:
    return re.sub(r"\s+", " ", node.text_content()).strip() if node is not None else ""


def parse_price(price_text: str) -> tuple[int | None, int | None, bool]:
    """'от 1 200 - 2 600 ₽' -> (1200, 2600, False); 'Вход свободный' -> (0, 0, True)."""
    low = price_text.lower()
    if "свобод" in low or "бесплат" in low:
        return 0, 0, True
    nums = [int(n.replace("\u00a0", "").replace(" ", "")) for n in re.findall(r"\d[\d\s\u00a0]*", price_text)]
    nums = [n for n in nums if n > 0]
    if not nums:
        return None, None, False
    return min(nums), max(nums), False


def parse_dt(date_text: str) -> str | None:
    m = re.search(r"(\d{2})\.(\d{2})\.(\d{4})(?:[,\s]+(\d{1,2}):(\d{2}))?", date_text)
    if not m:
        return None
    d, mo, y, hh, mm = m.groups()
    dt = datetime(int(y), int(mo), int(d), int(hh or 0), int(mm or 0), tzinfo=TZ_LOCAL)
    return dt.isoformat()


SMALL_WORDS = {
    "в", "во", "и", "на", "с", "со", "по", "для", "от", "до", "из", "к", "ко",
    "о", "об", "у", "за", "не", "а", "но", "или", "при", "под", "над", "про",
    "без", "сквозь", "же", "бы", "ли", "чем",
}

GENRE_BALLET = ("балет", "щелкунчик")
GENRE_KIDS = (
    "сказка", "солдатик", "золушка", "щелкунчик", "царевна", "морозко",
    "лягушка", "пушистая", "кукольн", "детск", "ёлочн", "елка", "ёлка",
    "гном", "мульт",
)


def clean_title(raw: str) -> tuple[str, str | None]:
    """Возвращает (заголовок, рекламный хвост).

    Сайт печатает ЗАГОЛОВКИ КАПСОМ, а театр драмы дописывает в название акцию
    («…». Скидка для пенсионеров 30% …). Хвост отрезаем в отдельное поле.
    """
    s = re.sub(r"\s+", " ", raw).strip()
    s = re.sub(r'"([^"]*)"', "«\\1»", s)  # прямые кавычки -> ёлочки

    promo = None
    m = re.match(r"^(«[^»]*»|“[^”]*”)\s*\.\s+(.+)$", s)
    if m:
        s, promo = m.group(1), m.group(2).strip()

    letters = [c for c in s if c.isalpha()]
    if letters and sum(c.isupper() for c in letters) / len(letters) >= 0.8:
        s = title_case_ru(s)
    return s, promo


VOWELS = "АЕЁИОУЫЭЮЯAEOUY"


def title_case_ru(s: str) -> str:
    """'БАЛЕТ «ЩЕЛКУНЧИК»' -> 'Балет «Щелкунчик»', 'А. БАРАНОВ' -> 'А. Баранов'.

    Регистр-схема — как в предложении: заглавная в начале названия, после точки
    и в начале цитаты в «ёлочках»; служебные слова и остальное — строчными.
    """
    out: list[str] = []
    in_quote, cap_next = False, True
    for word in s.split(" "):
        m = re.match(r"^([«\"'(\[]*)([^«»\"'()\[\]]*)([»\"')\]]*)$", word)
        if not m:
            out.append(word)
            continue
        pre, core, post = m.groups()
        bare = core.rstrip(".,:;!?")
        tail = core[len(bare):]
        if not bare:
            out.append(word)
            continue

        starts_quote = "«" in pre
        capitalize = cap_next or starts_quote

        if len(bare) == 1 and bare.isupper() and tail.startswith("."):   # инициал «А.»
            new = bare
        elif re.fullmatch(r"[IVXLCХІ]+", bare) and bare.isupper():        # «ХХ века»
            new = bare
        elif 2 <= len(bare) <= 4 and bare.isupper() and not any(c in VOWELS for c in bare):
            new = bare                                                   # «ДК», «ТЮЗ»
        elif bare.lower() in SMALL_WORDS and not capitalize:
            new = bare.lower()
        elif capitalize:
            new = bare[:1].upper() + bare[1:].lower()
        else:
            new = bare.lower()

        out.append(pre + new + tail + post)
        if starts_quote:
            in_quote = True
        if "»" in post:
            in_quote = False
        cap_next = tail.endswith((".", "!", "?"))
    return " ".join(out)


def infer_genre(title: str, source_key: str, age: str | None) -> tuple[str, list[str]]:
    low = title.lower()
    tags: list[str] = []
    if age in {"0+", "6+"} and any(k in low for k in GENRE_KIDS):
        tags.append("Детям")
    if "экскурс" in low:
        return "Экскурсия", tags
    if "лекц" in low:
        return "Лекция", tags
    if "выставк" in low:
        return "Выставка", tags
    if any(k in low for k in GENRE_BALLET):
        return "Балет", tags
    if source_key in {"drama", "gulliver"}:
        return "Спектакль", tags
    if any(k in low for k in ("спектакл", "театр", "балет")):
        return "Спектакль", tags
    return "Концерт", tags



def extract_cards(doc, source: Source) -> list[dict]:
    cards = doc.xpath(f'//div[contains(concat(" ", normalize-space(@class), " "), " afisha_item ")]')
    if not cards:
        cards = doc.xpath('//div[contains(@class, "events__item")]')
    log(f"  cards found: {len(cards)}")
    items: list[dict] = []
    for card in cards:
        ext_id = card.get("id") or ""
        m = re.search(r"_(\d+)$", ext_id)
        ext_id = m.group(1) if m else ext_id

        a = card.xpath('.//div[contains(@class,"name_t")]//a')[0] if card.xpath('.//div[contains(@class,"name_t")]//a') else None
        raw_title = text_of(a) if a is not None else ""
        page_url = (a.get("href") or "").strip() if a is not None else ""
        if not raw_title:
            continue
        title, promo = clean_title(raw_title)
        if not title:
            continue

        date_txt = text_of(_first(card, ".//div[contains(@class,'date_t')]"))
        date_iso = parse_dt(date_txt)
        if not date_iso:
            continue

        hall = text_of(_first(card, ".//div[contains(@class,'zal_t')]"))
        place = text_of(_first(card, ".//div[contains(@class,'place')]"))
        price_txt = text_of(_first(card, ".//div[contains(@class,'price_t')]"))
        age = text_of(_first(card, ".//div[contains(@class,'age_t')]"))
        announce = text_of(_first(card, ".//div[contains(@class,'anons_t')]"))

        img_el = _first(card, ".//div[contains(@class,'img_t')]")
        image_url = None
        if img_el is not None:
            style = img_el.get("style") or ""
            mm = re.search(r"url\(([^)]+)\)", style)
            if mm:
                image_url = mm.group(1).strip("'\"")
                if image_url and image_url.startswith("/"):
                    base = re.match(r"(https?://[^/]+)", source.url)
                    image_url = (base.group(1) if base else "") + image_url

        buy_a = _first(card, ".//div[contains(@class,'afisha_buy')]//a")
        deep = (buy_a.get("data-ticket-url") or "").strip() if buy_a is not None else ""
        href = (buy_a.get("href") or "").strip() if buy_a is not None else ""
        ticket_url = deep or (href if href.startswith("http") else "")
        partner = partner_of(ticket_url)

        price_min, price_max, is_free = parse_price(price_txt)

        classes = card.get("class") or ""
        tags: list[str] = []
        if card.xpath('.//*[contains(@class,"events__item-prop--pushkin")]'):
            tags.append("Пушкинская карта")
        if "premiere" in classes or card.xpath('.//*[contains(@class,"events__item-prop--premiere")]'):
            tags.append("Премьера")
        if is_free:
            tags.append("Бесплатно")

        genre, genre_tags = infer_genre(title, source.key, age or None)
        for t in genre_tags:
            if t not in tags:
                tags.append(t)

        items.append({
            "external_id": f"{source.key}-{ext_id}" if ext_id else None,
            "title": title,
            "genre": genre,
            "date_start": date_iso,
            "venue_id": source.venue_id,
            "hall": hall or None,
            "place_raw": place or None,
            "price_min": price_min,
            "price_max": price_max,
            "is_free": is_free,
            "price_text": price_txt or None,
            "age_limit": age or None,
            "announce": announce or promo or None,
            "image_url": image_url,
            "ticket_url": ticket_url or None,
            "ticket_partner": partner,
            "source": source.key,
            "source_url": page_url or source.url,
            "tags": tags,
        })
    return items


def _first(node, xpath: str):
    found = node.xpath(xpath)
    return found[0] if found else None


def partner_of(url: str) -> str | None:
    if not url:
        return None
    for needle, name in (
        ("quicktickets.ru", "QuickTickets"),
        ("showhall", "Касса театра"),
        ("afisha.yandex.ru", "Яндекс Афиша"),
        ("kassy.ru", "Kassir.ru"),
        ("ktko45.ru", "Сайт площадки"),
    ):
        if needle in url:
            return name
    return None


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--only", action="append", help="filarmonia | drama | gulliver")
    ap.add_argument("--month", default="декабрь", help="месяц по-русски")
    ap.add_argument("--cache", action="store_true", help="не ходить в сеть, взять из tools/raw")
    ap.add_argument("--debug", action="store_true")
    args = ap.parse_args()

    month_num = MONTHS.get(args.month.lower())
    if not month_num:
        log(f"Неизвестный месяц: {args.month}")
        return 2
    year = datetime.now(TZ_LOCAL).year if month_num >= datetime.now(TZ_LOCAL).month else datetime.now(TZ_LOCAL).year + 1

    all_items: list[dict] = []
    for src in SOURCES:
        if args.only and src.key not in args.only:
            continue
        if not src.enabled:
            log(f"[{src.key}] пропущен: источник не отдаёт события в HTML (см. комментарий в SOURCES)")
            continue
        url = src.url % urllib.parse.quote(args.month)
        log(f"[{src.key}] {url}")
        try:
            html = fetch(url, f"{src.key}_{year}-{month_num:02d}.html", use_cache=args.cache)
        except Exception as exc:  # сеть может отвалиться — источник просто пропускаем
            log(f"  !! {type(exc).__name__}: {exc}")
            continue
        doc = lxml_html.fromstring(html)
        items = extract_cards(doc, src)
        log(f"  parsed: {len(items)}")
        if args.debug and items:
            log(json.dumps(items[0], ensure_ascii=False, indent=2))
        all_items.extend(items)

    # дедупликация по (venue, title, date) — на сайте бывают дубли «слот 19:00 / 21:30»
    seen, unique = set(), []
    for it in all_items:
        key = (it["venue_id"], it["title"].lower(), it["date_start"])
        if key in seen:
            continue
        seen.add(key)
        unique.append(it)

    unique.sort(key=lambda e: e["date_start"])
    now = datetime.now(TZ_LOCAL).isoformat(timespec="seconds")
    for it in unique:
        stamp = it["date_start"][:10]
        digest = hashlib.sha1(f"{it['source']}|{it['title']}|{it['date_start']}".encode()).hexdigest()[:6]
        it["id"] = f"ev-{it['source']}-{stamp}-{digest}"
        it["status"] = "draft"
        it["created_at"] = it.get("created_at") or now
        it["updated_at"] = now
        it["description"] = it.get("announce") or None

    OUT.mkdir(parents=True, exist_ok=True)
    payload = {
        "generated_at": now,
        "month": args.month,
        "count": len(unique),
        "events": unique,
    }
    (OUT / "drafts-ktko.json").write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")
    log(f"\nВсего черновиков: {len(unique)} -> tools/out/drafts-ktko.json")
    by_venue: dict[str, int] = {}
    for it in unique:
        by_venue[it["venue_id"]] = by_venue.get(it["venue_id"], 0) + 1
    for vid, n in sorted(by_venue.items()):
        log(f"  {vid}: {n}")
    no_link = sum(1 for it in unique if not it.get("ticket_url"))
    log(f"  без ссылки на покупку: {no_link}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
