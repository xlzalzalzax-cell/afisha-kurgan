#!/usr/bin/env python3
"""Обновляет кино в афише: Ultra Cinema и кинотеатр «Россия».

Собирает сегодняшние сеансы, по одному событию на фильм, с описанием
со страницы фильма. Заменяет только события source=ultra-cinema и
source=cinema-rossiya, остальные не трогает.

    python tools/cinema_update.py --events app/data/events.json
    python tools/cinema_update.py --events /var/www/afisha/data/events.json --build
"""

from __future__ import annotations

import argparse
import hashlib
import http.cookiejar
import json
import re
import subprocess
import sys
import urllib.parse
import urllib.request
from datetime import datetime, timedelta, timezone
from pathlib import Path

from lxml import html as LH

ROOT = Path(__file__).resolve().parents[1]
DEFAULT_EVENTS = ROOT / "app" / "data" / "events.json"
ULTRA_URL = "https://kurgan.ultra-cinema.ru/"
ROSSIYA_URL = "https://premierzal.ru/theatre/rossiya-2/schedule"
TZ = timezone(timedelta(hours=5))
HEADERS = {"User-Agent": "Mozilla/5.0 (afisha-kurgan)"}


def text(node) -> str:
    return " ".join(node.text_content().split()) if node is not None else ""


def fetch(url: str, opener=None) -> str:
    req = urllib.request.Request(url, headers=HEADERS)
    if opener is not None:
        with opener.open(req, timeout=30) as response:
            return response.read().decode("utf-8", "replace")
    with urllib.request.urlopen(req, timeout=30) as response:
        return response.read().decode("utf-8", "replace")


# ── Ultra Cinema ────────────────────────────────────────────────────────────

def ultra_description(url: str) -> str:
    if not url:
        return ""
    try:
        page = fetch(url)
        tree = LH.fromstring(page)
        for raw in tree.xpath("//script[@type='application/ld+json']/text()"):
            try:
                data = json.loads(raw)
            except Exception:
                continue
            nodes = [data] + (data.get("@graph") or [] if isinstance(data, dict) else [])
            for node in nodes:
                if isinstance(node, dict) and node.get("@type") == "Movie" and node.get("description"):
                    return " ".join(str(node["description"]).split())[:4000]
    except Exception:
        pass
    return ""


def collect_ultra(today) -> list[dict]:
    tree = LH.fromstring(fetch(ULTRA_URL))
    films: dict[str, dict] = {}
    for raw in tree.xpath("//script[@type='application/ld+json']/text()"):
        try:
            data = json.loads(raw)
        except Exception:
            continue
        for item in data.get("@graph") or []:
            if item.get("@type") != "ScreeningEvent":
                continue
            movie = item.get("workPresented") or {}
            name = (movie.get("name") or "").strip()
            if not name:
                continue
            film = films.setdefault(name, {
                "url": movie.get("url"), "image": movie.get("image"),
                "genres": movie.get("genre") or [], "rating": movie.get("contentRating"),
                "duration": movie.get("duration"), "sessions": [], "prices": [],
            })
            start = item.get("startDate")
            if start:
                film["sessions"].append(datetime.fromisoformat(start.replace("Z", "+00:00")).astimezone(TZ))
            price = (item.get("offers") or {}).get("price")
            if price:
                film["prices"].append(price)

    events = []
    for name, film in films.items():
        sessions = [s for s in film["sessions"] if s.date() == today]
        if not sessions:
            continue
        start = min(sessions)
        end = datetime(today.year, today.month, today.day, 23, 59, tzinfo=TZ)
        digest = hashlib.sha1(f"ultra|{name}|{today}".encode("utf-8")).hexdigest()[:8]
        times = " · ".join(sorted({s.strftime("%H:%M") for s in sessions}))
        duration = (film.get("duration") or "").replace("PT", "").replace("H", " ч ").replace("M", " мин").strip()
        synopsis = ultra_description(film.get("url")) or f"Фильм в прокате кинотеатра Ultra Cinema. Жанр: {', '.join(film['genres'])}."
        description = synopsis
        if duration:
            description += f"\n\nПродолжительность: {duration}."
        description += f"\n\nСеансы сегодня: {times}."
        events.append({
            "id": f"ev-cinema-ultra-{digest}", "title": name, "genre": "Кино", "genres": ["Кино"],
            "date_start": start.isoformat(timespec="seconds"), "date_end": end.isoformat(timespec="seconds"),
            "venue_id": "ven-ultra-cinema", "hall": None,
            "price_min": min(film["prices"]) if film["prices"] else None,
            "price_max": max(film["prices"]) if film["prices"] else None,
            "is_free": False, "age_limit": film.get("rating"), "description": description,
            "image_url": film.get("image"), "ticket_url": film.get("url"), "ticket_partner": "Ultra Cinema",
            "source": "ultra-cinema", "source_url": film.get("url"), "tags": ["Кино"],
            "status": "published", "announce": None,
        })
    return events


# ── Кинотеатр «Россия» ──────────────────────────────────────────────────────

def rossiya_details(url: str, opener) -> tuple[str, str]:
    try:
        page = fetch(url, opener)
        tree = LH.fromstring(page)
        desc = tree.xpath("//div[contains(@class,'film-card__description')]")
        duration = tree.xpath("//div[contains(@class,'film-card__duration')]")
        return (text(desc[0]) if desc else "", text(duration[0]) if duration else "")
    except Exception:
        return "", ""


def collect_rossiya(today) -> list[dict]:
    jar = http.cookiejar.CookieJar()
    opener = urllib.request.build_opener(urllib.request.HTTPCookieProcessor(jar))
    tree = LH.fromstring(fetch(ROSSIYA_URL, opener))

    events = []
    for item in tree.xpath("//div[contains(@class,'schedule__item')]"):
        title_node = item.xpath(".//a[contains(@class,'film-mini__title')]")
        if not title_node:
            continue
        title = text(title_node[0])
        if not title:
            continue
        href = urllib.parse.urljoin(ROSSIYA_URL, title_node[0].get("href") or "")
        item_text = text(item)
        age_match = re.search(r"\b(\d{1,2}\+)\b", item_text)
        genre_nodes = item.xpath(".//div[contains(@class,'film-mini__genre')]")
        genre = text(genre_nodes[0]) if genre_nodes else ""
        poster_nodes = item.xpath(".//img[contains(@class,'film-mini__poster')]/@src")
        poster = poster_nodes[0] if poster_nodes else None

        sessions = []
        for s in item.xpath(".//div[contains(@class,'schedule__session-time')]"):
            raw_date = (s.get("data-film-date") or "").strip()
            try:
                day = datetime.strptime(raw_date, "%d.%m.%Y").date()
            except ValueError:
                continue
            if day != today:
                continue
            time_node = s.xpath(".//div[contains(@class,'session-picker__item-time')]//div[contains(@class,'value')]")
            if not time_node:
                continue
            hhmm = text(time_node[0])
            match = re.match(r"(\d{1,2}):(\d{2})", hhmm)
            if not match:
                continue
            price_text = text(s.xpath(".//div[contains(@class,'session-picker__item-price')]")[0]) \
                if s.xpath(".//div[contains(@class,'session-picker__item-price')]") else ""
            price_match = re.search(r"(\d[\d\s]*)", price_text)
            price = int(price_match.group(1).replace(" ", "")) if price_match else None
            sessions.append((int(match.group(1)), int(match.group(2)), price))

        if not sessions:
            continue
        sessions.sort()
        start = datetime(today.year, today.month, today.day, sessions[0][0], sessions[0][1], tzinfo=TZ)
        end = datetime(today.year, today.month, today.day, 23, 59, tzinfo=TZ)
        prices = [p for _, _, p in sessions if p]
        times = " · ".join(f"{h:02d}:{m:02d}" for h, m, _ in sessions)
        synopsis, duration = rossiya_details(href, opener)
        if not synopsis:
            synopsis = f"Фильм в прокате кинотеатра «Россия». Жанр: {genre or 'кино'}."
        description = synopsis
        if duration:
            description += f"\n\nПродолжительность: {duration}."
        description += f"\n\nСеансы сегодня: {times}."
        digest = hashlib.sha1(f"rossiya|{title}|{today}".encode("utf-8")).hexdigest()[:8]
        events.append({
            "id": f"ev-cinema-rossiya-{digest}", "title": title, "genre": "Кино", "genres": ["Кино"],
            "date_start": start.isoformat(timespec="seconds"), "date_end": end.isoformat(timespec="seconds"),
            "venue_id": "ven-cinema-rossiya", "hall": None,
            "price_min": min(prices) if prices else None, "price_max": max(prices) if prices else None,
            "is_free": False, "age_limit": age_match.group(1) if age_match else None,
            "description": description, "image_url": poster, "ticket_url": href,
            "ticket_partner": "Касса театра", "source": "cinema-rossiya", "source_url": href,
            "tags": ["Кино"], "status": "published", "announce": None,
        })
    return events


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--events", default=str(DEFAULT_EVENTS))
    parser.add_argument("--build", action="store_true")
    parser.add_argument("--build-script", default=None)
    parser.add_argument("--dry-run", action="store_true")
    args = parser.parse_args()

    events_path = Path(args.events)
    data = json.loads(events_path.read_text(encoding="utf-8"))
    events = data.get("events") or []
    today = datetime.now(TZ).date()
    replaced = set()
    fresh: list[dict] = []

    for source, name, collector in (
        ("ultra-cinema", "Ultra Cinema", collect_ultra),
        ("cinema-rossiya", "Россия", collect_rossiya),
    ):
        try:
            films = collector(today)
        except Exception as exc:
            print(f"{name}: ошибка — {exc}")
            continue
        replaced.add(source)
        fresh.extend(films)
        print(f"{name}: фильмов на {today}: {len(films)}")

    if not replaced:
        print("ни один киноисточник не обновился")
        return 1

    kept = [e for e in events if e.get("source") not in replaced]
    updated = kept + fresh
    data["events"] = updated
    data["count"] = len(updated)
    print(f"итого событий: {len(updated)} (было {len(events)})")
    if args.dry_run:
        return 0
    events_path.write_text(json.dumps(data, ensure_ascii=False, indent=1), encoding="utf-8")

    if args.build:
        script = Path(args.build_script) if args.build_script else ROOT / "tools" / "build_data.py"
        result = subprocess.run([sys.executable, "-X", "utf8", str(script)],
                                cwd=str(script.parent.parent), capture_output=True, text=True, timeout=180)
        print((result.stdout or result.stderr or "").strip()[-400:])
        if result.returncode != 0:
            return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
