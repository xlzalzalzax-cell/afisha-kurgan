#!/usr/bin/env python3
"""Автосбор событий из HTML-афиш по общим правилам группы источников.

Правила группы «Афиши и агрегаторы» лежат в tools/source_groups.json.
Скрипт берёт активные источники этой группы, извлекает события общими
экстракторами и отправляет новые записи в админку на проверку.
"""

from __future__ import annotations

import argparse
import difflib
import hashlib
import json
import os
import re
import sys
import urllib.parse
import urllib.request
from datetime import datetime, timedelta, timezone
from pathlib import Path

from lxml import html as LH

ROOT = Path(__file__).resolve().parent
OUT = ROOT / "out"
GROUPS = ROOT / "source_groups.json"
CREDENTIALS = ROOT / "bin" / "admin_import.json"
TZ = timezone(timedelta(hours=5))
UA = "Mozilla/5.0 (AfishaKurgan aggregator collector)"
MONTHS = {
    "января": 1, "февраля": 2, "марта": 3, "апреля": 4, "мая": 5, "июня": 6,
    "июля": 7, "августа": 8, "сентября": 9, "октября": 10, "ноября": 11, "декабря": 12,
}
CINEMA_VENUES = {"ven-ultra-cinema", "ven-cinema-rossiya", "ven-cinema-pushka",
                 "ven-cinema-klumba", "ven-cinema-rio", "ven-kinoteatr-pushka"}
LOGFILE = OUT / "aggregators.log"


def log(line: str) -> None:
    stamp = datetime.now(TZ).isoformat(timespec="seconds")
    text = f"{stamp} {line}"
    print(text, flush=True)
    OUT.mkdir(parents=True, exist_ok=True)
    with LOGFILE.open("a", encoding="utf-8") as fh:
        fh.write(text + "\n")


def api(base: str, path: str, token: str | None = None, payload: dict | None = None) -> dict:
    data = json.dumps(payload, ensure_ascii=False).encode("utf-8") if payload is not None else None
    headers = {"Content-Type": "application/json"} if data else {}
    if token:
        headers["X-Admin-Token"] = token
    req = urllib.request.Request(base.rstrip("/") + path, data=data, headers=headers,
                                 method="POST" if data is not None else "GET")
    with urllib.request.urlopen(req, timeout=45) as resp:
        return json.loads(resp.read().decode("utf-8"))


def credentials() -> tuple[str, str]:
    login = os.environ.get("AFISHA_ADMIN_LOGIN", "")
    password = os.environ.get("AFISHA_ADMIN_PASSWORD", "")
    if (not login or not password) and CREDENTIALS.exists():
        try:
            saved = json.loads(CREDENTIALS.read_text(encoding="utf-8-sig"))
            login = login or saved.get("login", "")
            password = password or saved.get("password", "")
        except Exception:
            pass
    return login, password


def group_rules(group_id: str = "events-html") -> dict:
    try:
        data = json.loads(GROUPS.read_text(encoding="utf-8"))
        group = next((g for g in data.get("groups", []) if g.get("id") == group_id), {})
        return group.get("rules") or {}
    except Exception:
        return {}


def clean_text(value: str) -> str:
    return re.sub(r"\s+", " ", value or "").strip()


def fetch(url: str) -> str:
    req = urllib.request.Request(url, headers={"User-Agent": UA})
    with urllib.request.urlopen(req, timeout=40) as resp:
        return resp.read().decode("utf-8", "replace")


def parse_date_text(text: str, today: datetime) -> datetime | None:
    """Понимает «31 марта, 19:00», «16 декабря 2026 19:00» и похожие форматы."""
    if not text:
        return None
    m = re.search(r"(\d{1,2})\s+(января|февраля|марта|апреля|мая|июня|июля|августа|сентября|октября|ноября|декабря)"
                  r"(?:\s+(20\d{2}))?", text, re.I)
    if not m:
        return None
    day, month_name, year_s = m.group(1), m.group(2), m.group(3)
    tm = re.search(r"(\d{1,2}):(\d{2})", text)
    if not tm:
        return None
    month = MONTHS[month_name.lower()]
    year = int(year_s) if year_s else today.year
    try:
        dt = datetime(year, month, int(day), int(tm.group(1)), int(tm.group(2)), tzinfo=TZ)
    except ValueError:
        return None
    if not year_s and dt < today:
        try:
            dt = dt.replace(year=year + 1)
        except ValueError:
            return None
    return dt


def parse_iso(value: str) -> datetime | None:
    if not value:
        return None
    try:
        dt = datetime.fromisoformat(value.replace("Z", "+00:00"))
        return dt.astimezone(TZ)
    except Exception:
        return None


def normalize_candidate(item: dict, source: dict, today: datetime, horizon_days: int = 365) -> dict | None:
    title = clean_text(item.get("title") or "")
    if not title:
        return None
    dt = parse_iso(item.get("start") or "") or parse_date_text(item.get("date_text") or "", today)
    if not dt:
        return None
    if dt < today or (dt - today).days > horizon_days:
        return None
    venue_text = " ".join(x for x in (item.get("venue") or "", item.get("title") or "") if x)
    # импортируем функцию определения площадки из общих правил VK
    try:
        from vk_to_drafts import detect_venue
        venue_id = detect_venue(venue_text)
    except Exception:
        venue_id = None
    if not venue_id or venue_id in CINEMA_VENUES:
        return None
    image = item.get("image") or ""
    if image and image.startswith("/"):
        image = urllib.parse.urljoin(source.get("url") or "", image)
    src_url = item.get("url") or ""
    if src_url and src_url.startswith("/"):
        src_url = urllib.parse.urljoin(source.get("url") or "", src_url)
    price_text = item.get("price") or ""
    prices = [int(x.replace(" ", "")) for x in re.findall(r"\d[\d\s]*", price_text) if x.strip()]
    age_match = re.search(r"\b(\d{1,2}\+)\b", clean_text(item.get("age") or item.get("description") or ""))
    description = clean_text(item.get("description") or "")
    if description:
        description = description[:4000]
    digest = hashlib.sha1(f"{source.get('url')}|{title}|{dt.isoformat()}|{venue_id}".encode("utf-8")).hexdigest()[:10]
    return {
        "id": f"ev-agg-{digest}",
        "title": title[:200],
        "genre": "Событие",
        "genres": ["Событие"],
        "date_start": dt.replace(second=0, microsecond=0).isoformat(timespec="seconds"),
        "venue_id": venue_id,
        "hall": None,
        "price_min": min(prices) if prices else None,
        "price_max": max(prices) if prices else None,
        "is_free": False,
        "age_limit": age_match.group(1) if age_match else None,
        "description": description or f"Событие найдено в источнике {source.get('name') or source.get('url')}.",
        "image_url": image or None,
        "ticket_url": src_url or source.get("url"),
        "ticket_partner": source.get("name") or "Афиша",
        "source": "aggregator",
        "source_url": src_url or source.get("url"),
        "tags": ["Афиша"],
        "status": "draft",
        "announce": None,
        "group_id": "events-html",
        "source_id": source.get("id"),
    }


def jsonld_events(raw: str) -> list[dict]:
    out = []
    doc = LH.fromstring(raw)
    for node in doc.xpath("//script[@type='application/ld+json']/text()"):
        try:
            data = json.loads(node)
        except Exception:
            continue
        stack = data if isinstance(data, list) else [data]
        for entry in stack:
            if not isinstance(entry, dict):
                continue
            graph = entry.get("@graph") if isinstance(entry.get("@graph"), list) else []
            for obj in [entry, *graph]:
                if not isinstance(obj, dict):
                    continue
                if obj.get("@type") == "ItemList":
                    for li in obj.get("itemListElement") or []:
                        ev = li.get("item") if isinstance(li, dict) else None
                        if isinstance(ev, dict) and ev.get("@type") == "Event":
                            out.append(jsonld_item(ev))
                elif obj.get("@type") == "Event":
                    out.append(jsonld_item(obj))
    return [x for x in out if x]


def jsonld_item(ev: dict) -> dict:
    location = ev.get("location") or {}
    if isinstance(location, list):
        location = location[0] if location else {}
    image = ev.get("image") or ""
    if isinstance(image, list):
        image = image[0] if image else ""
    return {
        "title": ev.get("name") or "",
        "start": ev.get("startDate") or "",
        "venue": location.get("name") or "",
        "url": ev.get("url") or "",
        "image": image if isinstance(image, str) else "",
        "description": ev.get("description") or "",
        "age": ev.get("typicalAgeRange") or "",
    }


def yandex_events(raw: str, base: str) -> list[dict]:
    doc = LH.fromstring(raw)
    out = []
    for card in doc.xpath("//*[@data-component='EventCard' or @data-test-id='eventCard.root']"):
        title = clean_text(" ".join(card.xpath(".//*[@data-test-id='eventCard.eventInfoTitle']//text()")))
        if not title:
            continue
        href = card.xpath(".//a[@data-test-id='eventCard.link']/@href")
        if not href:
            continue
        details = " ".join(clean_text(" ".join(x.itertext())) for x in card.xpath(".//*[@data-test-id='eventCard.eventInfoDetails']//li"))
        place = card.xpath(".//*[@data-test-id='eventCard.placeTitle']/@title")
        place_text = " ".join(place) or clean_text(" ".join(card.xpath(".//*[@data-test-id='eventCard.placeTitle']//text()")))
        image = card.xpath(".//img/@data-src") or card.xpath(".//img/@src")
        price = clean_text(" ".join(card.xpath(".//*[@data-test-id='eventCard.priceLink']//text()")))
        out.append({"title": title, "date_text": details, "venue": place_text,
                    "url": urllib.parse.urljoin(base, href[0]), "image": image[0] if image else "",
                    "price": price})
    return out


def afishagoroda_events(raw: str, base: str) -> list[dict]:
    doc = LH.fromstring(raw)
    out = []
    for card in doc.xpath("//*[@data-event-card]"):
        title = card.get("data-title") or ""
        href = card.get("data-href") or ""
        when = card.get("data-when") or ""
        venue = " ".join(card.xpath(".//*[contains(@class,'k-card__venue-text')]//text()"))
        out.append({"title": title, "date_text": when, "venue": venue,
                    "url": urllib.parse.urljoin(base, href), "image": card.get("data-image") or "",
                    "price": card.get("data-price") or ""})
    return out


def kassy_events(raw: str, base: str) -> list[dict]:
    doc = LH.fromstring(raw)
    out = []
    for li in doc.xpath("//li[.//a[contains(@class,'event_link')]]"):
        link = li.xpath(".//a[contains(@class,'event_link')]")
        if not link:
            continue
        title = clean_text(" ".join(link[0].itertext()))
        href = link[0].get("href") or ""
        venue_text = clean_text(" ".join(li.xpath(".//p[contains(@class,'venue')]//text()")))
        message = clean_text(" ".join(li.xpath(".//p[contains(@class,'message')]//text()")))
        price = clean_text(" ".join(li.xpath(".//div[contains(@class,'price_line')]//text()")))
        image = li.xpath(".//img/@src")
        out.append({"title": title, "date_text": venue_text, "venue": venue_text,
                    "url": urllib.parse.urljoin(base, href), "image": image[0] if image else "",
                    "price": price, "description": message})
    return out


def afisha45_events(raw: str, base: str) -> list[dict]:
    doc = LH.fromstring(raw)
    out = []
    for card in doc.xpath("//div[contains(@class,'item-horizontal')]"):
        h3 = card.xpath(".//h3/a")
        if not h3:
            continue
        title = clean_text(" ".join(h3[0].itertext()))
        href = h3[0].get("href") or ""
        date_text = clean_text(" ".join(card.xpath(".//*[contains(@class,'date')]//text()")))
        place = clean_text(" ".join(card.xpath(".//*[contains(@class,'place')]//text()")))
        text = clean_text(" ".join(card.xpath(".//*[contains(@class,'text')]//text()")))
        image = card.xpath(".//img/@src")
        out.append({"title": title, "date_text": date_text, "venue": place,
                    "url": urllib.parse.urljoin(base, href), "image": image[0] if image else "",
                    "description": text})
    return out


def extract(raw: str, base: str) -> list[dict]:
    items = jsonld_events(raw)
    items += yandex_events(raw, base)
    items += afishagoroda_events(raw, base)
    items += kassy_events(raw, base)
    items += afisha45_events(raw, base)
    return items


STOP_WORDS = {"концерт", "спектакль", "фестиваль", "новогодний", "новогоднее", "новогодняя",
              "праздник", "программа", "встреча", "шоу", "вечер", "мероприятие", "курган", "кургане"}


def title_tokens(value: str) -> set[str]:
    return {w for w in re.findall(r"[а-яёa-z0-9]{3,}", (value or "").lower()) if w not in STOP_WORDS}


def similar_title(a: str, b: str) -> bool:
    na = re.sub(r"[^a-zа-яё0-9]+", " ", (a or "").lower()).strip()
    nb = re.sub(r"[^a-zа-яё0-9]+", " ", (b or "").lower()).strip()
    if not na or not nb:
        return False
    if difflib.SequenceMatcher(None, na, nb).ratio() >= 0.68:
        return True
    ta, tb = title_tokens(na), title_tokens(nb)
    if len(ta) >= 2 and len(tb) >= 2 and ta & tb:
        return len(ta & tb) / min(len(ta), len(tb)) >= 0.6
    return False


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--url", default="https://afisha-kurgan.ru")
    ap.add_argument("--source-id", default="")
    ap.add_argument("--limit", type=int, default=200)
    ap.add_argument("--dry-run", action="store_true")
    args = ap.parse_args()

    rules = group_rules("events-html")
    base = args.url.rstrip("/")
    login, password = credentials()
    if not login or not password:
        log("нет логина/пароля админки")
        return 2
    api_base = base + "/admin/api"
    token = api(api_base, "/login", payload={"login": login, "password": password})["token"]
    sources = api(api_base, "/sources", token).get("items") or []
    sources = [s for s in sources if s.get("active", True) and s.get("group_id") == "events-html"
               and (not args.source_id or s.get("id") == args.source_id)]

    state = api(api_base, "/state", token)
    existing = (state.get("published") or []) + (state.get("drafts") or [])
    horizon = int(rules.get("horizon_days") or 365)
    mode = rules.get("mode") or "draft"
    today = datetime.now(TZ)
    imported = 0
    for source in sources:
        url = source.get("url") or ""
        try:
            raw = fetch(url)
            candidates = extract(raw, url)
        except Exception as exc:
            log(f"{source.get('name')}: ошибка {type(exc).__name__}: {exc}")
            continue
        seen: list[dict] = []
        accepted_source = 0
        for cand in candidates[:max(1, args.limit)]:
            item = normalize_candidate(cand, source, today, horizon)
            if not item:
                continue
            duplicate = False
            for other in [*seen, *existing]:
                if (other.get("date_start") or "")[:16] != item["date_start"][:16]:
                    continue
                if other.get("venue_id") != item["venue_id"]:
                    continue
                if similar_title(other.get("title") or "", item["title"]):
                    duplicate = True
                    break
            if duplicate:
                continue
            seen.append(item)
            if args.dry_run:
                log(f"кандидат: {item['title']} | {item['date_start'][:16]} | {item['venue_id']}")
                accepted_source += 1
                continue
            try:
                result = api(api_base, "/drafts/import", token,
                             {"source": "aggregator", "events": [item]})
                if result.get("accepted"):
                    accepted_source += 1
                    imported += 1
                    if mode == "publish":
                        api(api_base, "/status", token,
                            {"id": item["id"], "status": "published",
                             "reason": "новое событие из агрегатора"})
            except Exception as exc:
                log(f"не удалось добавить {item['title']}: {exc}")
        log(f"{source.get('name')}: найдено {len(candidates)}, новых {accepted_source} (правила: {mode})")
    log(f"готово, новых черновиков: {imported}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
