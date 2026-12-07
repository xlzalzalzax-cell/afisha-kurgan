#!/usr/bin/env python3
"""Ежедневно обновляет фильмы Ultra Cinema в афише.

Собирает JSON-LD ScreeningEvent с сайта кинотеатра, оставляет по одному
событию на фильм (сеансы на сегодня) и заменяет прошлые записи
source=ultra-cinema. Остальные события не трогает.

    python tools/cinema_update.py            # обновить app/data/events.json
    python tools/cinema_update.py --dry-run  # показать, что будет
"""

from __future__ import annotations

import argparse
import hashlib
import json
import sys
import urllib.request
from datetime import datetime, timedelta, timezone
from pathlib import Path

from lxml import html as LH

ROOT = Path(__file__).resolve().parents[1]
EVENTS = ROOT / "app" / "data" / "events.json"
URL = "https://kurgan.ultra-cinema.ru/"
TZ = timezone(timedelta(hours=5))
VENUE = "ven-ultra-cinema"


def fetch_page() -> str:
    req = urllib.request.Request(URL, headers={"User-Agent": "Mozilla/5.0 (afisha-kurgan)"})
    with urllib.request.urlopen(req, timeout=30) as response:
        return response.read().decode("utf-8", "replace")


def movie_description(url: str) -> str:
    """Описание фильма с его страницы (JSON-LD Movie)."""
    if not url:
        return ""
    try:
        req = urllib.request.Request(url, headers={"User-Agent": "Mozilla/5.0 (afisha-kurgan)"})
        with urllib.request.urlopen(req, timeout=20) as response:
            page = response.read().decode("utf-8", "replace")
        tree = LH.fromstring(page)
        for raw in tree.xpath("//script[@type='application/ld+json']/text()"):
            try:
                data = json.loads(raw)
            except Exception:
                continue
            nodes = data.get("@graph") if isinstance(data, dict) else None
            for node in ([data] if isinstance(data, dict) else []) + (nodes or []):
                if node.get("@type") == "Movie" and node.get("description"):
                    return " ".join(str(node["description"]).split())[:4000]
    except Exception:
        return ""
    return ""


def collect(page: str, today) -> list[dict]:
    tree = LH.fromstring(page)
    screenings = []
    for raw in tree.xpath("//script[@type='application/ld+json']/text()"):
        try:
            data = json.loads(raw)
        except Exception:
            continue
        for node in data.get("@graph") or []:
            if node.get("@type") == "ScreeningEvent":
                screenings.append(node)

    films: dict[str, dict] = {}
    for item in screenings:
        movie = item.get("workPresented") or {}
        name = (movie.get("name") or "").strip()
        if not name:
            continue
        film = films.setdefault(name, {
            "url": movie.get("url"),
            "image": movie.get("image"),
            "genres": movie.get("genre") or [],
            "rating": movie.get("contentRating"),
            "duration": movie.get("duration"),
            "sessions": [],
            "prices": [],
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
        film["description"] = movie_description(film.get("url"))
        synopsis = film.get("description") or ""
        if not synopsis:
            synopsis = f"Фильм в прокате кинотеатра Ultra Cinema. Жанр: {', '.join(film['genres'])}."
        description = synopsis
        if duration:
            description += f"\n\nПродолжительность: {duration}."
        description += f"\n\nСеансы сегодня: {times}."
        events.append({
            "id": f"ev-cinema-ultra-{digest}",
            "title": name,
            "genre": "Кино",
            "genres": ["Кино"],
            "date_start": start.isoformat(timespec="seconds"),
            "date_end": end.isoformat(timespec="seconds"),
            "venue_id": VENUE,
            "hall": None,
            "price_min": min(film["prices"]) if film["prices"] else None,
            "price_max": max(film["prices"]) if film["prices"] else None,
            "is_free": False,
            "age_limit": film.get("rating"),
            "description": description,
            "image_url": film.get("image"),
            "ticket_url": film.get("url"),
            "ticket_partner": "Ultra Cinema",
            "source": "ultra-cinema",
            "source_url": film.get("url"),
            "tags": ["Кино"],
            "status": "published",
            "announce": None,
        })
    return events


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--dry-run", action="store_true")
    args = parser.parse_args()

    today = datetime.now(TZ).date()
    try:
        page = fetch_page()
        films = collect(page, today)
    except Exception as exc:
        print(f"ошибка загрузки Ultra Cinema: {exc}")
        return 1

    data = json.loads(EVENTS.read_text(encoding="utf-8"))
    events = data.get("events") or []
    kept = [e for e in events if e.get("source") != "ultra-cinema"]
    updated = kept + films
    data["events"] = updated
    data["count"] = len(updated)
    print(f"фильмов на {today}: {len(films)} (было {len(events) - len(kept)})")
    if args.dry_run:
        for item in films:
            print(f"  · {item['title']} — {item['date_start'][11:16]}, от {item['price_min']} ₽")
        return 0
    EVENTS.write_text(json.dumps(data, ensure_ascii=False, indent=1), encoding="utf-8")
    print(f"записано в {EVENTS}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
