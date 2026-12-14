#!/usr/bin/env python3
"""Обновляет кино в афише: Ultra Cinema, «Россия», «Пушка» и «Клумба».

Собирает сегодняшние сеансы, по одному событию на фильм, с описанием
со страницы фильма. Заменяет только события своих киноисточников,
остальные не трогает.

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
PUSHKA_URL = "https://cinema.pushka.club/kurgan/pushka"
PUSHKA_API = "https://cinema.pushka.club/!/ajax/schedule"
KLUMBA_URL = "https://klumba-cinema.ru/"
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
    base_raw = fetch(ULTRA_URL)
    dates = {today}
    for match in re.finditer(r'href="/\?date=(\d{4}-\d{2}-\d{2})', base_raw):
        try:
            day = datetime.strptime(match.group(1), "%Y-%m-%d").date()
        except ValueError:
            continue
        if today <= day <= today + timedelta(days=31):
            dates.add(day)

    films: dict[str, dict] = {}
    for day in sorted(dates):
        raw = base_raw if day == today else fetch(f"{ULTRA_URL}?date={day.isoformat()}")
        tree = LH.fromstring(raw)
        for raw_json in tree.xpath("//script[@type='application/ld+json']/text()"):
            try:
                data = json.loads(raw_json)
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
                start_date = item.get("startDate")
                if start_date:
                    film["sessions"].append(datetime.fromisoformat(start_date.replace("Z", "+00:00")).astimezone(TZ))
                price = (item.get("offers") or {}).get("price")
                if price:
                    film["prices"].append(price)

    events = []
    for name, film in films.items():
        by_day: dict = {}
        for session in film["sessions"]:
            day = session.date()
            if day < today or (day - today).days > 31:
                continue
            by_day.setdefault(day, []).append(session)
        duration = (film.get("duration") or "").replace("PT", "").replace("H", " ч ").replace("M", " мин").strip()
        synopsis = ultra_description(film.get("url")) or f"Фильм в прокате кинотеатра Ultra Cinema. Жанр: {', '.join(film['genres'])}."
        for day, sessions in sorted(by_day.items()):
            start = min(sessions)
            end = datetime(day.year, day.month, day.day, 23, 59, tzinfo=TZ)
            digest = hashlib.sha1(f"ultra|{name}|{day}".encode("utf-8")).hexdigest()[:8]
            times = " · ".join(sorted({s.strftime("%H:%M") for s in sessions}))
            description = synopsis
            if duration:
                description += f"\n\nПродолжительность: {duration}."
            description += f"\n\nСеансы на {day.strftime('%d.%m')}: {times}."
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

def collect_pushka(today) -> list[dict]:
    jar = http.cookiejar.CookieJar()
    opener = urllib.request.build_opener(urllib.request.HTTPCookieProcessor(jar))
    fetch(PUSHKA_URL, opener)
    data = json.loads(fetch(PUSHKA_API, opener))
    schedule = data.get("schedule") or {}
    films = data.get("films") or {}
    events = []
    for day_key, day_entries in sorted(schedule.items()):
        try:
            day = datetime.strptime(day_key, "%Y-%m-%d").date()
        except ValueError:
            continue
        if day < today or (day - today).days > 31:
            continue
        for entry in day_entries:
            film = films.get(str(entry.get("film_id")))
            if not film:
                continue
            sessions = []
            for showtimes in (entry.get("showtimes") or {}).values():
                for session in showtimes:
                    raw = session.get("date") or ""
                    match = re.search(r"(\d{1,2}):(\d{2})", session.get("time") or raw)
                    if not match:
                        continue
                    try:
                        price = int(session.get("price")) if session.get("price") is not None else None
                    except (TypeError, ValueError):
                        price = None
                    sessions.append((int(match.group(1)), int(match.group(2)), price))
            if not sessions:
                continue
            sessions.sort()
            title = (film.get("name") or "").strip()
            if not title:
                continue
            start = datetime(day.year, day.month, day.day, sessions[0][0], sessions[0][1], tzinfo=TZ)
            end = datetime(day.year, day.month, day.day, 23, 59, tzinfo=TZ)
            prices = [p for _, _, p in sessions if p]
            times = " · ".join(f"{h:02d}:{m:02d}" for h, m, _ in sessions)
            duration = film.get("duration")
            description = f"Фильм в прокате кинотеатра «Пушка» в ТРЦ «Пушкинский». Жанр: {film.get('genres') or 'кино'}."
            if duration:
                description += f"\n\nПродолжительность: {duration} мин."
            description += f"\n\nСеансы на {day.strftime('%d.%m')}: {times}."
            poster = film.get("thumb") or ""
            if poster.startswith("/"):
                poster = "https://cinema.pushka.club" + poster
            digest = hashlib.sha1(f"pushka|{title}|{day}".encode("utf-8")).hexdigest()[:8]
            events.append({
                "id": f"ev-cinema-pushka-{digest}", "title": title, "genre": "Кино", "genres": ["Кино"],
                "date_start": start.isoformat(timespec="seconds"), "date_end": end.isoformat(timespec="seconds"),
                "venue_id": "ven-cinema-pushka", "hall": None,
                "price_min": min(prices) if prices else None, "price_max": max(prices) if prices else None,
                "is_free": False, "age_limit": film.get("age"), "description": description,
                "image_url": poster or None, "ticket_url": film.get("url"), "ticket_partner": "Пушка",
                "source": "cinema-pushka", "source_url": PUSHKA_URL, "tags": ["Кино"],
                "status": "published", "announce": None,
            })
    return events


# ── Кинотеатр «Клумба» в ТРЦ «Стрекоза» ────────────────────────────────────

def klumba_day_schedule(raw: str) -> list[dict]:
    parts = []
    for match in re.finditer(r"self\.__next_f\.push\(\[1,(\".*?\")\]\)", raw, re.S):
        try:
            parts.append(json.loads(match.group(1)))
        except Exception:
            continue
    payload = "".join(parts)
    marker = '"daySchedule":'
    pos = payload.find(marker)
    if pos < 0:
        return []
    start = payload.find("[", pos)
    if start < 0:
        return []
    try:
        value, _ = json.JSONDecoder().raw_decode(payload[start:])
        return value if isinstance(value, list) else []
    except Exception:
        return []


def collect_klumba(today) -> list[dict]:
    base = fetch(KLUMBA_URL)
    date_values = sorted(set(re.findall(r'href="/\?date=(\d{2}\.\d{2}\.\d{4})"', base)))
    events = []
    for date_value in date_values:
        try:
            day = datetime.strptime(date_value, "%d.%m.%Y").date()
        except ValueError:
            continue
        if day < today or (day - today).days > 31:
            continue
        raw = fetch(f"{KLUMBA_URL}?date={date_value}")
        for film in klumba_day_schedule(raw):
            sessions = []
            for fmt in film.get("formats") or []:
                for hall in fmt.get("halls") or []:
                    for session in hall.get("sessions") or []:
                        match = re.search(r"(\d{1,2}):(\d{2})", session.get("time") or "")
                        if not match:
                            continue
                        price_match = re.search(r"(\d[\d\s]*)", session.get("price") or "")
                        price = int(price_match.group(1).replace(" ", "")) if price_match else None
                        sessions.append((int(match.group(1)), int(match.group(2)), price))
            if not sessions:
                continue
            sessions.sort()
            title = (film.get("name_raw") or film.get("title") or "").strip()
            title = re.sub(r"\s*\((?:2D|3D|4D|IMAX)[^)]*\)\s*$", "", title).strip()
            if not title:
                continue
            start = datetime(day.year, day.month, day.day, sessions[0][0], sessions[0][1], tzinfo=TZ)
            end = datetime(day.year, day.month, day.day, 23, 59, tzinfo=TZ)
            prices = [p for _, _, p in sessions if p]
            times = " · ".join(f"{h:02d}:{m:02d}" for h, m, _ in sessions)
            duration = film.get("duration")
            description = f"Фильм в прокате кинотеатра «Клумба» в ТРЦ «Стрекоза». Жанр: {film.get('genre') or 'кино'}."
            if duration:
                description += f"\n\nПродолжительность: {duration} мин."
            description += f"\n\nСеансы на {day.strftime('%d.%m')}: {times}."
            poster = film.get("preview") or ""
            if poster.startswith("/"):
                poster = "https://klumba-cinema.ru" + poster
            filmbase_id = film.get("filmbase_id")
            ticket_url = f"https://klumba-cinema.ru/filmbase/{filmbase_id}/" if filmbase_id else KLUMBA_URL
            digest = hashlib.sha1(f"klumba|{title}|{day}".encode("utf-8")).hexdigest()[:8]
            events.append({
                "id": f"ev-cinema-klumba-{digest}", "title": title, "genre": "Кино", "genres": ["Кино"],
                "date_start": start.isoformat(timespec="seconds"), "date_end": end.isoformat(timespec="seconds"),
                "venue_id": "ven-cinema-klumba", "hall": None,
                "price_min": min(prices) if prices else None, "price_max": max(prices) if prices else None,
                "is_free": False, "age_limit": film.get("mpaa"), "description": description,
                "image_url": poster or None, "ticket_url": ticket_url, "ticket_partner": "Клумба",
                "source": "cinema-klumba", "source_url": KLUMBA_URL, "tags": ["Кино"],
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
    base_raw = fetch(ROSSIYA_URL, opener)

    dates: list = []
    match = re.search(r'"enabledDates":\[(.*?)\]', base_raw, re.S)
    if match:
        try:
            for raw in json.loads("[" + match.group(1) + "]"):
                day = datetime.strptime(raw, "%Y-%m-%d").date()
                if today <= day <= today + timedelta(days=31):
                    dates.append(day)
        except Exception:
            pass
    if not dates:
        dates = [today + timedelta(days=offset) for offset in range(0, 10)]

    events = []
    detail_cache: dict[str, tuple[str, str]] = {}
    for day in sorted(set(dates)):
        page_url = ROSSIYA_URL + "?" + urllib.parse.urlencode(
            {"TheatreScheduleSearch[date]": day.strftime("%d.%m.%Y")})
        try:
            tree = LH.fromstring(fetch(page_url, opener))
        except Exception:
            continue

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
                    session_day = datetime.strptime(raw_date, "%d.%m.%Y").date()
                except ValueError:
                    continue
                if session_day != day:
                    continue
                time_node = s.xpath(".//div[contains(@class,'session-picker__item-time')]//div[contains(@class,'value')]")
                if not time_node:
                    continue
                hhmm = text(time_node[0])
                time_match = re.match(r"(\d{1,2}):(\d{2})", hhmm)
                if not time_match:
                    continue
                price_text = text(s.xpath(".//div[contains(@class,'session-picker__item-price')]")[0]) \
                    if s.xpath(".//div[contains(@class,'session-picker__item-price')]") else ""
                price_match = re.search(r"(\d[\d\s]*)", price_text)
                price = int(price_match.group(1).replace(" ", "")) if price_match else None
                sessions.append((int(time_match.group(1)), int(time_match.group(2)), price))

            if not sessions:
                continue
            sessions.sort()
            start = datetime(day.year, day.month, day.day, sessions[0][0], sessions[0][1], tzinfo=TZ)
            end = datetime(day.year, day.month, day.day, 23, 59, tzinfo=TZ)
            prices = [p for _, _, p in sessions if p]
            times = " · ".join(f"{h:02d}:{m:02d}" for h, m, _ in sessions)
            if href not in detail_cache:
                detail_cache[href] = rossiya_details(href, opener)
            synopsis, duration = detail_cache[href]
            if not synopsis:
                synopsis = f"Фильм в прокате кинотеатра «Россия». Жанр: {genre or 'кино'}."
            description = synopsis
            if duration:
                description += f"\n\nПродолжительность: {duration}."
            description += f"\n\nСеансы на {day.strftime('%d.%m')}: {times}."
            digest = hashlib.sha1(f"rossiya|{title}|{day}".encode("utf-8")).hexdigest()[:8]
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
        ("cinema-pushka", "Пушка", collect_pushka),
        ("cinema-klumba", "Клумба", collect_klumba),
    ):
        try:
            films = collector(today)
        except Exception as exc:
            print(f"{name}: ошибка — {exc}")
            continue
        replaced.add(source)
        fresh.extend(films)
        print(f"{name}: событий с сеансами на {today}: {len(films)}")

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
