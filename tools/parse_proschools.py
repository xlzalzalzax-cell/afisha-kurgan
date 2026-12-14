#!/usr/bin/env python3
"""Резервный сбор сеансов театра кукол «Гулливер» с ProSchools.

QuickTickets с сервера закрыт DDoS-Guard, поэтому этот парсер берёт
опубликованные сеансы с страницы ProSchools. Он не заменяет QuickTickets:
если сеанс уже есть в афише, concerts_refresh его не добавит повторно.

    python tools/parse_proschools.py
    python tools/parse_proschools.py --dry-run

Результат: tools/out/drafts-proschools.json
"""

from __future__ import annotations

import argparse
import hashlib
import json
import re
import urllib.request
from datetime import datetime, timezone, timedelta
from pathlib import Path

from lxml import html as LH

ROOT = Path(__file__).resolve().parent
OUT = ROOT / "out"
BASE = "https://pro-schools.ru"
LISTING = BASE + "/afisha/kurgan/"
VENUE_ID = "ven-gulliver"
TZ = timezone(timedelta(hours=5))
UA = "Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/159.0.0.0 Safari/537.36"

SESSION_RE = re.compile(r"(\d{4}-\d{2}-\d{2})\s*·\s*(\d{1,2}:\d{2})")
CLEAN_TITLE_RE = re.compile(r"^(?:спектакль|сказка|концерт|шоу|балет|опера|мюзикл)\s+", re.I)


def fetch(url: str) -> str:
    req = urllib.request.Request(url, headers={"User-Agent": UA, "Accept-Language": "ru-RU,ru;q=0.9"})
    with urllib.request.urlopen(req, timeout=40) as resp:
        return resp.read().decode("utf-8", errors="replace")


def clean_title(value: str) -> str:
    value = (value or "").strip()
    value = CLEAN_TITLE_RE.sub("", value)
    return value.strip(" «»\"'")


def parse_event(url: str, title_from_card: str = "") -> list[dict]:
    raw = fetch(url)
    doc = LH.fromstring(raw)
    data = None
    for text in doc.xpath("//script[@type='application/ld+json']/text()"):
        try:
            item = json.loads(text)
        except Exception:
            continue
        if isinstance(item, dict) and item.get("@type") == "Event":
            data = item
            break
    if not data:
        return []
    location = (data.get("location") or {}).get("name") or ""
    if "Гулливер" not in location:
        return []

    title = clean_title(data.get("name") or title_from_card)
    start = data.get("startDate") or ""
    offers = data.get("offers") or {}
    price = offers.get("price")
    try:
        price = int(float(price)) if price not in (None, "") else None
    except (ValueError, TypeError):
        price = None
    image = data.get("image") or ""
    if isinstance(image, list):
        image = image[0] if image else ""
    description = re.sub(r"\s+", " ", data.get("description") or "").strip()
    ticket_url = offers.get("url") or url
    slug = url.rstrip("/").rsplit("/", 1)[-1]
    age_match = re.search(r"Возрастной ценз\s*(\d{1,2})\+", doc.text_content())
    age_limit = f"{age_match.group(1)}+" if age_match else None

    sessions = []
    headings = doc.xpath("//h2[contains(normalize-space(.), 'Опубликованные сеансы')]")
    if headings:
        for node in headings[0].itersiblings():
            if node.tag == "h2":
                break
            text = " ".join(node.text_content().split())
            match = SESSION_RE.search(text)
            if match:
                sessions.append((match.group(1), match.group(2)))
    if not sessions and start:
        stamp = datetime.fromisoformat(start)
        sessions.append((stamp.date().isoformat(), stamp.strftime("%H:%M")))

    events: list[dict] = []
    seen = set()
    for day, clock in sessions:
        if (day, clock) in seen:
            continue
        seen.add((day, clock))
        digest = hashlib.sha1(f"{slug}|{day}|{clock}".encode("utf-8")).hexdigest()[:6]
        event = {
            "id": f"ev-proschools-{day}-{digest}",
            "title": title,
            "genre": "Спектакль",
            "genres": ["Спектакль"],
            "date_start": f"{day}T{clock}:00+05:00",
            "venue_id": VENUE_ID,
            "hall": None,
            "price_min": price,
            "price_max": price,
            "is_free": price == 0,
            "age_limit": age_limit,
            "description": description,
            "image_url": image,
            "ticket_url": ticket_url,
            "ticket_partner": "QuickTickets / ProSchools",
            "source": "proschools",
            "source_url": url,
            "tags": ["Афиша", "Резерв"],
            "status": "draft",
        }
        events.append(event)
    return events


def cards_from_page(url: str) -> list[tuple[str, str]]:
    doc = LH.fromstring(fetch(url))
    result: list[tuple[str, str]] = []
    for card in doc.xpath("//article[contains(@class, 'ps-ssr-card')]"):
        link = card.xpath(".//h2/a/@href")
        if not link:
            continue
        paragraphs = [" ".join(p.text_content().split()) for p in card.xpath(".//p")]
        if not any("Гулливер" in p for p in paragraphs):
            continue
        title = " ".join(card.xpath(".//h2/a")[0].text_content().split())
        result.append((link[0], title))
    return result


def collect(dry_run: bool = False) -> list[dict]:
    cards: dict[str, str] = {}
    empty_pages = 0
    for page in range(1, 9):
        url = LISTING if page == 1 else f"{LISTING}page/{page}/"
        try:
            found = cards_from_page(url)
        except Exception as exc:  # noqa: BLE001
            print(f"ProSchools: страница {page} не прочитана: {type(exc).__name__}: {exc}")
            break
        if not found:
            empty_pages += 1
            if empty_pages >= 2:
                break
            continue
        empty_pages = 0
        for href, title in found:
            cards[BASE + href if href.startswith("/") else href] = title

    print(f"ProSchools: карточек Гулливера {len(cards)}")
    events: list[dict] = []
    for url, title in cards.items():
        try:
            events.extend(parse_event(url, title))
        except Exception as exc:  # noqa: BLE001
            print(f"ProSchools: {url} — {type(exc).__name__}: {exc}")

    today = datetime.now(TZ).date().isoformat()
    events = [e for e in events if (e.get("date_start") or "")[:10] >= today]
    events.sort(key=lambda e: (e.get("date_start") or "", e.get("title") or ""))
    if not dry_run:
        OUT.mkdir(parents=True, exist_ok=True)
        (OUT / "drafts-proschools.json").write_text(
            json.dumps({"events": events, "count": len(events)}, ensure_ascii=False, indent=1),
            encoding="utf-8",
        )
    print(f"ProSchools: сеансов {len(events)}")
    return events


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--dry-run", action="store_true")
    args = ap.parse_args()
    collect(args.dry_run)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
