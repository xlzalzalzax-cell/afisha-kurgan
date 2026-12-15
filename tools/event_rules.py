#!/usr/bin/env python3
"""Общие правила сравнения событий: дубли, похожие названия, полнота записи."""

from __future__ import annotations

import difflib
import re

STOPWORDS = re.compile(
    r"\b(балет|концерт|спектакль|опера|мюзикл|шоу|премьера|постановка|вечер|программа|"
    r"фестиваль|новогодний|новогоднее|новогодняя|праздник|встреча|курган|кургане)\b",
    re.IGNORECASE,
)

# Чем выше приоритет, тем более «основную» запись оставляем при дубле.
SOURCE_PRIORITY = {
    "filarmonia": 50, "drama": 50, "manual": 45, "vk": 40,
    "kassir": 20, "quicktickets": 20, "cinema-rossiya": 20,
    "ultra-cinema": 20, "cinema-pushka": 20, "cinema-klumba": 20,
    "aggregator": 10,
}


def normalize_title(text: str) -> str:
    text = (text or "").lower().replace("ё", "е")
    text = re.sub(r"[«»\"'`\-–—:,.!?()\[\]]", " ", text)
    text = STOPWORDS.sub(" ", text)
    return re.sub(r"\s+", " ", text).strip()


def similarity(a: str, b: str) -> float:
    a, b = normalize_title(a), normalize_title(b)
    if not a or not b:
        return 0.0
    if a == b or a in b or b in a:
        return 1.0
    return difflib.SequenceMatcher(None, a, b).ratio()


def normalize_content(text: str) -> str:
    text = (text or "").lower().replace("ё", "е")
    return re.sub(r"[^0-9a-zа-яе]+", " ", text).strip()


def content_signature(event: dict, limit: int = 300) -> str:
    """Нормализованное начало описания: ловит дубли с разными заголовками."""
    text = normalize_content(event.get("description") or "")
    if len(text) < 80:
        return ""
    return text[:limit]


def content_similarity(a: dict, b: dict) -> float:
    x = normalize_content(a.get("description") or "")
    y = normalize_content(b.get("description") or "")
    if len(x) < 80 or len(y) < 80:
        return 0.0
    if content_signature(a) and content_signature(a) == content_signature(b):
        return 1.0
    return difflib.SequenceMatcher(None, x[:1000], y[:1000]).ratio()


def score(event: dict) -> int:
    """Насколько запись полная: фото важнее описания, описание важнее цены."""
    return sum([
        3 if event.get("image_url") else 0,
        3 if (event.get("description") or "").strip() and not (event.get("description") or "").startswith("Событие найдено") else 0,
        1 if event.get("price_min") is not None else 0,
        1 if event.get("price_max") is not None else 0,
        1 if event.get("ticket_url") else 0,
        1 if event.get("age_limit") else 0,
        1 if event.get("tags") else 0,
        1 if event.get("hall") else 0,
        1 if event.get("source_url") else 0,
        SOURCE_PRIORITY.get(event.get("source") or "", 0) // 10,
    ])


def minutes_of(iso: str) -> int:
    try:
        return int(iso[11:13]) * 60 + int(iso[14:16])
    except (ValueError, IndexError):
        return -10_000


CINEMA_SOURCES = {"cinema-rossiya", "ultra-cinema", "cinema-pushka", "cinema-klumba"}


def is_duplicate(a: dict, b: dict, window_minutes: int = 30, threshold: float = 0.6) -> bool:
    """Один и тот же вечер: совпали площадка, дата, время и заголовок/описание.

    Сравнение по описанию нужно для постов об одном событии, где заголовок
    извлёкся по-разному: «Назад в будущее» и «Мы возвращаемся к золотым хитам».
    """
    # В кино разные фильмы могут начинаться одновременно и иметь похожие
    # названия; дублями их не считаем — за кино следит отдельный сборщик.
    if (a.get("source") in CINEMA_SOURCES) or (b.get("source") in CINEMA_SOURCES):
        return False
    if (a.get("venue_id") or "") != (b.get("venue_id") or ""):
        return False
    if (a.get("date_start") or "")[:10] != (b.get("date_start") or "")[:10]:
        return False
    if abs(minutes_of(a.get("date_start", "")) - minutes_of(b.get("date_start", ""))) > window_minutes:
        return False
    if similarity(a.get("title") or "", b.get("title") or "") >= threshold:
        return True
    return content_similarity(a, b) >= 0.85


def pick_richer(a: dict, b: dict) -> tuple[dict, dict]:
    """Возвращает (оставить, убрать). Опубликованное важнее черновика."""
    a_pub = a.get("status") == "published"
    b_pub = b.get("status") == "published"
    if a_pub != b_pub:
        return (a, b) if a_pub else (b, a)
    sa, sb = score(a), score(b)
    if sa != sb:
        return (a, b) if sa > sb else (b, a)
    pa = SOURCE_PRIORITY.get(a.get("source") or "", 0)
    pb = SOURCE_PRIORITY.get(b.get("source") or "", 0)
    return (a, b) if pa >= pb else (b, a)
