#!/usr/bin/env python3
"""Парсер Kassir.ru по Кургану: события площадок, у которых нет своего парсинга.

Источник — JSON-LD (schema.org/Event) на страницах каталога. Он отдаёт название,
дату, площадку, цену, постер и ссылку на событие, поэтому парсер устойчивее
к вёрстке, чем разбор карточек.

    python tools/parse_kassir.py            # черновики в tools/out/drafts-kassir.json
    python tools/parse_kassir.py --cache    # без сети, из tools/raw/kassir-*.html

Публикация — как обычно: tools/admin.py export → правка → import.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import re
import sys
import time
import urllib.request
from datetime import datetime, timedelta, timezone
from pathlib import Path

from lxml import html as lxml_html

ROOT = Path(__file__).resolve().parent
PROJECT = ROOT.parent
RAW = ROOT / "raw"
OUT = ROOT / "out"
UA = "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AfishaKurganMVP/0.1"
TZ = timezone(timedelta(hours=5))  # Asia/Yekaterinburg

# страницы каталога: жанр проставляется по разделу
PAGES = [
    ("https://kurgan.kassir.ru/koncert", "Концерт"),
    ("https://kurgan.kassir.ru/bilety-v-teatr", "Спектакль"),
    ("https://kurgan.kassir.ru/bilety-na-drugoe/vystavki?sort=0", "Выставка"),
    ("https://kurgan.kassir.ru/bilety-na-festival", "Фестиваль"),
    ("https://kurgan.kassir.ru/bilety-na-shou", "Шоу"),
]

# название площадки у Kassir -> id в venues.json
VENUE_MATCHERS = [
    (("филармония",), "ven-filarmonia"),
    (("драм", "театр драмы"), "ven-drama"),
    (("машиностроител",), "ven-dkm"),
    (("железнодорожник",), "ven-dkzh"),
    (("свобода",), "ven-svoboda"),
    (("ледовый", "парышев"), "ven-ledovyi"),
    (("современник",), "ven-sovremennik"),
    (("спутник",), "ven-sputnik"),
]

KIDS = ("сказка", "детск", "ёлка", "елка", "малыш", "кукольн", "щелкунчик")


def venue_id_for(name: str) -> str | None:
    low = (name or "").lower()
    for keys, vid in VENUE_MATCHERS:
        if any(k in low for k in keys):
            return vid
    return None


def fetch(url: str, cache_name: str, use_cache: bool) -> str:
    path = RAW / cache_name
    if use_cache and path.exists():
        return path.read_text(encoding="utf-8")
    req = urllib.request.Request(url, headers={"User-Agent": UA})
    html = urllib.request.urlopen(req, timeout=45).read().decode("utf-8", "replace")
    RAW.mkdir(parents=True, exist_ok=True)
    path.write_text(html, encoding="utf-8")
    return html


def parse_jsonld(html_text: str) -> list[dict]:
    """Достаёт все узлы Event из любых блоков application/ld+json."""
    events: list[dict] = []
    for block in re.findall(r'<script[^>]*application/ld\+json[^>]*>(.*?)</script>', html_text, re.S):
        try:
            data = json.loads(block.strip())
        except json.JSONDecodeError:
            continue
        nodes = data.get("@graph") if isinstance(data, dict) else None
        if nodes is None:
            nodes = data if isinstance(data, list) else [data]
        for node in nodes:
            if isinstance(node, dict) and node.get("@type") == "Event":
                events.append(node)
    return events


def local_iso(raw: str) -> str | None:
    """Kassir отдаёт городское время с нулевым смещением — приводим к +05:00."""
    if not raw:
        return None
    try:
        dt = datetime.fromisoformat(raw.replace("Z", "+00:00"))
    except ValueError:
        return None
    return dt.replace(tzinfo=TZ).isoformat()


def make_id(url: str, title: str, date_iso: str) -> str:
    digest = hashlib.sha1(f"kassir|{title}|{date_iso}".encode()).hexdigest()[:6]
    return f"ev-kassir-{date_iso[:10]}-{digest}"


def normalize(node: dict, genre: str, now: datetime) -> dict | None:
    title = (node.get("name") or "").strip()
    if not title:
        return None
    url = node.get("url") or ""
    if not url:
        return None
    location = node.get("location") or {}
    venue_name = location.get("name") or ""
    venue_id = venue_id_for(venue_name)
    if not venue_id:
        return {"_skipped": True, "title": title, "venue": venue_name}

    date_iso = local_iso(node.get("startDate") or "")
    if not date_iso:
        return None
    start = datetime.fromisoformat(date_iso)
    if start + timedelta(hours=4) < now:
        return None

    offers = node.get("offers") or {}
    price = offers.get("price")
    try:
        price = int(float(price)) if price is not None else None
    except (TypeError, ValueError):
        price = None

    image = node.get("image") or {}
    image_url = image.get("contentUrl") if isinstance(image, dict) else None

    tags: list[str] = []
    if any(k in title.lower() for k in KIDS):
        tags.append("Детям")

    return {
        "id": make_id(url, title, date_iso),
        "title": title,
        "genre": genre,
        "date_start": date_iso,
        "date_end": local_iso(node.get("endDate") or ""),
        "venue_id": venue_id,
        "venue_raw": venue_name,
        "hall": None,
        "price_min": price,
        "price_max": None,
        "is_free": False,
        "price_text": f"от {price} ₽" if price else None,
        "age_limit": None,
        "description": None,
        "image_url": image_url,
        "ticket_url": url,
        "ticket_partner": "Kassir.ru",
        "source": "kassir",
        "source_url": url,
        "tags": tags,
        "status": "draft",
        "created_at": now.isoformat(timespec="seconds"),
        "updated_at": now.isoformat(timespec="seconds"),
    }


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--cache", action="store_true")
    args = ap.parse_args()

    now = datetime.now(TZ)
    collected: dict[str, dict] = {}
    skipped: dict[str, int] = {}

    for url, genre in PAGES:
        cache_name = "kassir-" + re.sub(r"[^a-z0-9]+", "-", url.split("kassir.ru/")[-1]).strip("-") + ".html"
        try:
            html_text = fetch(url, cache_name, args.cache)
        except Exception as exc:  # noqa: BLE001
            print(f"[{genre}] {url}: сеть недоступна — {type(exc).__name__}")
            continue
        nodes = parse_jsonld(html_text)
        fresh = 0
        for node in nodes:
            item = normalize(node, genre, now)
            if not item:
                continue
            if item.get("_skipped"):
                venue = item["venue"]
                skipped[venue] = skipped.get(venue, 0) + 1
                continue
            if item["id"] not in collected:
                collected[item["id"]] = item
                fresh += 1
        print(f"[{genre}] {url.split('kassir.ru/')[-1]}: узлов {len(nodes)}, новых {fresh}")
        time.sleep(0.4)  # вежливость к чужому серверу

    events = sorted(collected.values(), key=lambda e: e["date_start"])
    payload = {
        "generated_at": now.isoformat(timespec="seconds"),
        "source": "kassir.ru",
        "count": len(events),
        "events": events,
    }
    OUT.mkdir(parents=True, exist_ok=True)
    (OUT / "drafts-kassir.json").write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")

    print(f"\nЧерновиков Kassir: {len(events)} -> tools/out/drafts-kassir.json")
    by_venue: dict[str, int] = {}
    for e in events:
        by_venue[e["venue_id"]] = by_venue.get(e["venue_id"], 0) + 1
    for vid, n in sorted(by_venue.items(), key=lambda kv: -kv[1]):
        print(f"  {vid}: {n}")
    if skipped:
        print("\nНе сопоставлены площадки (события пропущены):")
        for name, n in sorted(skipped.items(), key=lambda kv: -kv[1]):
            print(f"  {n:>2}  {name}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
