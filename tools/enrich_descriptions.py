#!/usr/bin/env python3
"""Добирает описания событий со страниц источников.

    python tools/enrich_descriptions.py                # дописать недостающие
    python tools/enrich_descriptions.py --limit 10     # только проверить
    python tools/enrich_descriptions.py --dry-run      # ничего не писать

Правила: берём og:description / meta description, иначе первый содержательный
абзац страницы. Ничего не придумываем: нет текста у источника — остаётся пусто.
"""

from __future__ import annotations

import argparse
import json
import re
import sys
import urllib.request
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

from lxml import etree
from lxml import html as lxml_html

ROOT = Path(__file__).resolve().parent.parent
EVENTS = ROOT / "app" / "data" / "events.json"
UA = "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AfishaKurganBot/0.1"

MAX_DESC = 4000
BAD_PHRASES = (
    "купить билет", "заказать билет", "оставить отзыв", "поделиться",
    "загрузка", "политика конфиденциальности", "все права защищены",
)


def clean(text: str) -> str:
    text = re.sub(r"<[^>]+>", " ", text)
    text = text.replace("\xa0", " ").replace("&nbsp;", " ")
    text = re.sub(r"\s+", " ", text).strip()
    return text


def fetch(url: str, timeout: int = 20) -> str | None:
    try:
        req = urllib.request.Request(url, headers={"User-Agent": UA})
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            raw = resp.read()
        for enc in ("utf-8", "cp1251"):
            try:
                return raw.decode(enc)
            except UnicodeDecodeError:
                continue
        return raw.decode("utf-8", "replace")
    except Exception:
        return None


def description_from(page: str) -> str:
    try:
        tree = lxml_html.fromstring(page)
    except Exception:
        return ""

    # 1. мета-теги
    for xpath in (
        "//meta[@property='og:description']/@content",
        "//meta[@name='description']/@content",
        "//meta[@name='twitter:description']/@content",
    ):
        vals = tree.xpath(xpath)
        if vals:
            text = clean(vals[0])
            if len(text) >= 40:
                return text

    # 2. типовые блоки с описанием
    for xpath in (
        "//*[contains(@class,'event-description')]",
        "//*[contains(@class,'detail-text')]",
        "//*[contains(@class,'event__text')]",
        "//*[contains(@class,'description')]",
        "//article",
    ):
        nodes = tree.xpath(xpath)
        for node in nodes:
            text = clean(node.text_content())
            if len(text) >= 60 and not any(b in text.lower() for b in BAD_PHRASES):
                return text[:MAX_DESC]

    # 3. первый содержательный абзац
    for node in tree.xpath("//p"):
        text = clean(node.text_content())
        if len(text) >= 60 and not any(b in text.lower() for b in BAD_PHRASES):
            return text[:MAX_DESC]
    return ""


def page_text(page: str, xpath: str) -> str:
    """Полный текст блока страницы с сохранением абзацев."""
    try:
        tree = lxml_html.fromstring(page)
    except Exception:
        return ""
    best = ""
    for node in tree.xpath(xpath):
        raw = etree.tostring(node, encoding="unicode")
        raw = re.sub(r"<br\s*/?>", "\n", raw)
        raw = re.sub(r"</(p|div|li|h[1-6]|tr)>", "\n", raw)
        text = lxml_html.fromstring("<div>" + raw + "</div>").text_content()
        lines = [" ".join(line.split()) for line in text.splitlines()]
        text = "\n\n".join(line for line in lines if line)
        if len(text) > len(best):
            best = text
    return best[:MAX_DESC]


def kassir_text(page: str) -> str:
    """Описание события с Kassir.ru: берём полный текст блока контента, а не SEO-мета."""
    return page_text(page, "//div[contains(@class,'content-block')]")


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--limit", type=int, default=0)
    ap.add_argument("--dry-run", action="store_true")
    ap.add_argument("--refresh", action="store_true", help="обновить и обрезанные описания (600+)")
    args = ap.parse_args()

    data = json.loads(EVENTS.read_text(encoding="utf-8"))
    events = data["events"]
    def needs_refresh(e: dict) -> bool:
        desc = (e.get("description") or "").strip()
        src = e.get("source_url") or ""
        seo_meta = "kassir.ru" in src and ("купить билеты" in desc.lower() or len(desc) < 400)
        fragment = desc.startswith(("Режиссёр", "Премьерный показ", "Стоимость:"))
        short_local = ("drama.ktko45.ru" in src or "filarmonia.ktko45.ru" in src) and len(desc) < 300
        return not desc or len(desc) >= 600 or seo_meta or fragment or short_local

    if args.refresh:
        missing = [e for e in events if needs_refresh(e)]
    else:
        missing = [e for e in events if not (e.get("description") or "").strip()]
    if args.limit:
        missing = missing[: args.limit]

    print(f"без описания: {len(missing)}")

    def work(event: dict) -> tuple[str, str]:
        url = event.get("source_url") or ""
        if not url:
            return event["id"], ""
        page = fetch(url)
        if not page:
            return event["id"], ""
        if "kassir.ru" in url:
            return event["id"], kassir_text(page)
        if "gulliver.ktko45.ru" in url:
            return event["id"], page_text(page, "//div[contains(@class,'performance-content-item')]//div[contains(@class,'col-md-7')]//p") or description_from(page)
        if "drama.ktko45.ru" in url:
            return event["id"], page_text(page, "//div[contains(@class,'repertoire-detail__text')]") or description_from(page)
        if "filarmonia.ktko45.ru" in url:
            return event["id"], page_text(page, "//div[contains(@class,'tob-description-text')]") or description_from(page)
        return event["id"], description_from(page)

    found = {}
    with ThreadPoolExecutor(max_workers=8) as pool:
        for event_id, text in pool.map(work, missing):
            if text:
                found[event_id] = text

    print(f"нашлось описаний: {len(found)} из {len(missing)}")
    for event_id, text in list(found.items())[:3]:
        print(f"  · {event_id}: {text[:90]}…")

    if args.dry_run:
        print("dry-run: файл не изменён")
        return 0

    by_id = {e["id"]: e for e in events}
    for event_id, text in found.items():
        if event_id in by_id:
            old = by_id[event_id].get("description") or ""
            if len(text) > len(old):
                by_id[event_id]["description"] = text
    EVENTS.write_text(json.dumps(data, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print(f"записано в {EVENTS}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
