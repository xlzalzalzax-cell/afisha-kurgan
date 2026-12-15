#!/usr/bin/env python3
"""Веб-админка афиши: сервер, вход по логинам, публикация событий.

Запуск:
    python tools/admin_server.py                     # http://127.0.0.1:8790/admin/
    python tools/admin_server.py --add-user anna --name "Анна"
    python tools/admin_server.py --list-users
    python tools/admin_server.py --set-password anna
    python tools/admin_server.py --remove-user anna

Пользователи хранятся в tools/out/admins.json (пароли — PBKDF2-SHA256).
Сессии живут в памяти сервера 12 часов; после перезапуска нужно войти снова.

Для автоматизации (парсеры, cron) можно задать общий сервисный токен:
    python tools/admin_server.py --token <секрет>

Структура файла:
  1. Константы, утилиты, конфиги источников.
  2. Auth — пользователи и сессии админки/организаторов.
  3. Store — чтение/запись JSON-данных, источников, проверок, черновиков.
  4. Api — бизнес-операции админки.
  5. Разбор HTTP-запросов и маршруты `/api/...`.
  6. `main()` — запуск локального сервера или CLI-команды.
"""

from __future__ import annotations

import argparse
import getpass
import hashlib
import hmac
import json
import os
import re
import secrets
import subprocess
import sys
import threading
import time
import traceback
from datetime import datetime, timezone, timedelta
from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, urlparse, quote
from urllib.request import Request, urlopen

ROOT = Path(__file__).resolve().parent
PROJECT = ROOT.parent
TZ = timezone(timedelta(hours=5))
SESSION_TTL = 12 * 3600

EDITABLE = (
    "title", "genre", "genres", "date_start", "date_end", "venue_id", "hall", "price_min", "price_max",
    "is_free", "age_limit", "description", "ticket_url", "ticket_partner",
    "image_url", "source_url", "tags", "announce", "performers", "district",
)

LOCK = threading.Lock()


TRANSLIT_MAP = {
    "а": "a", "б": "b", "в": "v", "г": "g", "д": "d", "е": "e", "ё": "e", "ж": "zh",
    "з": "z", "и": "i", "й": "y", "к": "k", "л": "l", "м": "m", "н": "n", "о": "o",
    "п": "p", "р": "r", "с": "s", "т": "t", "у": "u", "ф": "f", "х": "h", "ц": "c",
    "ч": "ch", "ш": "sh", "щ": "sch", "ъ": "", "ы": "y", "ь": "", "э": "e", "ю": "yu", "я": "ya",
}


def translit(text: str) -> str:
    return "".join(TRANSLIT_MAP.get(ch, ch) for ch in text.lower())


def now_iso() -> str:
    return datetime.now(TZ).isoformat(timespec="seconds")


def event_content_key(record: dict) -> str:
    """Отпечаток события для дедупликации, когда заголовки постов разные."""
    description = str(record.get("description") or "")
    normalized = re.sub(r"[^0-9a-zа-яе]+", " ", description.lower().replace("ё", "е")).strip()
    if len(normalized) < 80:
        return ""
    date_key = str(record.get("date_start") or "")[:16]
    venue_key = str(record.get("venue_id") or "")
    return hashlib.sha1(f"{date_key}|{venue_key}|{normalized[:300]}".encode("utf-8")).hexdigest()


def read_json(path: Path, default):
    if not path.exists():
        return default
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except (json.JSONDecodeError, OSError):
        return default


def write_json(path: Path, payload) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(path.suffix + ".tmp")
    tmp.write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")
    os.replace(tmp, path)


# ── Пользователи и сессии ─────────────────────────────────

class Auth:
    def __init__(self, path: Path):
        self.path = path
        self.sessions: dict[str, dict] = {}
        self.org_sessions: dict[str, dict] = {}
        self.lock = threading.Lock()

    # пароли
    @staticmethod
    def hash_password(password: str, salt: str | None = None, iterations: int = 200_000) -> str:
        salt = salt or secrets.token_hex(16)
        digest = hashlib.pbkdf2_hmac("sha256", password.encode("utf-8"), salt.encode("utf-8"), iterations)
        return f"pbkdf2_sha256${iterations}${salt}${digest.hex()}"

    @staticmethod
    def verify(password: str, stored: str) -> bool:
        try:
            algo, iterations, salt, digest = stored.split("$")
            if algo != "pbkdf2_sha256":
                return False
            candidate = hashlib.pbkdf2_hmac("sha256", password.encode("utf-8"),
                                            salt.encode("utf-8"), int(iterations))
            return hmac.compare_digest(candidate.hex(), digest)
        except (ValueError, TypeError):
            return False

    # хранилище
    def users(self) -> list[dict]:
        return read_json(self.path, {"users": []})["users"]

    def save(self, users: list[dict]) -> None:
        write_json(self.path, {"users": users})

    def add(self, login: str, password: str, name: str | None = None, role: str = "admin") -> dict:
        login = login.strip().lower()
        if not login or len(login) < 3:
            raise ValueError("логин минимум 3 символа")
        if len(password) < 8:
            raise ValueError("пароль минимум 8 символов")
        users = self.users()
        if any(u["login"] == login for u in users):
            raise ValueError(f"пользователь {login} уже есть")
        record = {
            "login": login,
            "name": name or login,
            "role": role,
            "hash": self.hash_password(password),
            "created_at": now_iso(),
        }
        users.append(record)
        self.save(users)
        return record

    def set_password(self, login: str, password: str) -> None:
        users = self.users()
        for user in users:
            if user["login"] == login:
                user["hash"] = self.hash_password(password)
                user["updated_at"] = now_iso()
                self.save(users)
                return
        raise KeyError(f"нет пользователя {login}")

    def remove(self, login: str) -> None:
        users = [u for u in self.users() if u["login"] != login]
        if len(users) == len(self.users()):
            raise KeyError(f"нет пользователя {login}")
        self.save(users)

    # сессии
    def login(self, login: str, password: str) -> dict | None:
        user = next((u for u in self.users() if u["login"] == login.strip().lower()), None)
        if not user or not self.verify(password, user["hash"]):
            return None
        token = secrets.token_urlsafe(24)
        session = {
            "login": user["login"], "name": user.get("name") or user["login"],
            "role": user.get("role", "admin"), "expires": time.time() + SESSION_TTL,
        }
        with self.lock:
            self.sessions = {t: s for t, s in self.sessions.items() if s["expires"] > time.time()}
            self.sessions[token] = session
        return {"token": token, **session}

    def org_session(self, token: str) -> dict | None:
        if not token:
            return None
        with self.lock:
            session = self.org_sessions.get(token)
            if not session or session["expires"] < time.time():
                self.org_sessions.pop(token, None)
                return None
            return session

    def login_organizer(self, record: dict) -> dict:
        token = secrets.token_urlsafe(24)
        session = {
            "login": record["login"],
            "name": record.get("org_name") or record["login"],
            "role": "organizer",
            "venue_id": record["venue_id"],
            "status": record.get("status", "pending"),
            "expires": time.time() + SESSION_TTL,
        }
        with self.lock:
            self.org_sessions[token] = session
        return {"token": token, **session}

    def drop_org_sessions(self, login: str) -> None:
        with self.lock:
            self.org_sessions = {t: s for t, s in self.org_sessions.items() if s["login"] != login}

    def session(self, token: str) -> dict | None:
        if not token:
            return None
        with self.lock:
            found = self.sessions.get(token)
            if not found:
                return None
            if found["expires"] < time.time():
                self.sessions.pop(token, None)
                return None
            found["expires"] = time.time() + SESSION_TTL  # продлеваем при активности
            return {k: v for k, v in found.items() if k != "expires"}

    def logout(self, token: str) -> None:
        with self.lock:
            self.sessions.pop(token, None)


# ── Данные ────────────────────────────────────────────────

DEFAULT_SOURCES = [
    {"id": "src-filarmonia", "name": "Курганская областная филармония", "url": "https://filarmonia.ktko45.ru/klassika/", "kind": "Афиша", "note": "Основная афиша филармонии, парсится автоматически", "active": True},
    {"id": "src-drama", "name": "Курганский театр драмы", "url": "https://drama.ktko45.ru/playbill/", "kind": "Афиша", "note": "Афиша театра драмы, парсится автоматически", "active": True},
        {"id": "src-ultra-cinema", "name": "Ultra Cinema · Курган", "url": "https://kurgan.ultra-cinema.ru/", "kind": "Кино", "note": "Расписание сеансов и фильмы", "active": True},
    {"id": "src-cinema-rossiya", "name": "Кинотеатр «Россия»", "url": "https://premierzal.ru/theatre/rossiya-2/schedule", "kind": "Кино", "note": "Расписание сеансов кинотеатра «Россия»", "active": True},
    {"id": "src-cinema-pushka", "name": "Кинотеатр «Пушка» · ТРЦ «Пушкинский»", "url": "https://cinema.pushka.club/kurgan/pushka", "kind": "Кино", "note": "Расписание сеансов кинотеатра «Пушка»", "active": True},
    {"id": "src-cinema-klumba", "name": "Кинотеатр «Клумба Синема» · ТРЦ «Стрекоза»", "url": "https://klumba-cinema.ru/", "kind": "Кино", "note": "Расписание сеансов кинотеатра «Клумба»", "active": True},
    {"id": "src-cinema-kupol", "name": "Кинотеатр «Купол»", "url": "http://kupol360.ru", "kind": "Кино", "note": "Сайт не отвечает — кинотеатр временно не работает", "active": False},
{"id": "src-hyper-city", "name": "Гипер Сити — ВКонтакте", "url": "https://vk.ru/hyper_city", "kind": "ВКонтакте", "note": "Мероприятия и кинопремьеры ТРЦ «Гипер Сити»", "active": True},
    {"id": "src-gulliver", "name": "Театр кукол «Гулливер»", "url": "https://gulliver.ktko45.ru/playbill/", "kind": "Афиша", "note": "Афиша подгружается скриптом — парсер пока выключен", "active": False},
    {"id": "src-kodnt-vk", "name": "КОДНТ · ВКонтакте", "url": "https://vk.com/kodnt45", "kind": "ВКонтакте", "note": "События Дома народного творчества", "active": True},
    {"id": "src-national-vk", "name": "КОДНТ · Национальная культура Зауралья", "url": "https://vk.com/national_culture45", "kind": "ВКонтакте", "note": "Национальные праздники и концерты", "active": True},
    {"id": "src-komo-vk", "name": "Курганское областное музейное объединение", "url": "https://vk.com/komo45", "kind": "ВКонтакте", "note": "Выставки и события музеев области", "active": True},
    {"id": "src-kokm-vk", "name": "Краеведческий музей · ВКонтакте", "url": "https://vk.com/kokm45", "kind": "ВКонтакте", "note": "Новости Краеведческого музея", "active": True},
    {"id": "src-kohm", "name": "Художественный музей им. Травникова", "url": "https://kohm.ru/", "kind": "Музей", "note": "Выставки Художественного музея", "active": True},
    {"id": "src-kraeved", "name": "Краеведческий музей", "url": "https://komo45.ru/museums/kraevedceskii-muzei/", "kind": "Музей", "note": "Краеведческий музей закрыт на ремонт", "active": True},
    {"id": "src-gdnt-vk", "name": "Городской Дом народного творчества", "url": "https://vk.ru/publicgdntd", "kind": "ВКонтакте", "note": "ГДНТ: концерты и городские праздники", "active": True},
    {"id": "src-svoboda-vk", "name": "Бар-клуб «Свобода»", "url": "https://vk.ru/svobodakurgan", "kind": "ВКонтакте", "note": "Концерты и вечеринки, афиша в сообществе", "active": True},
    {"id": "src-kassir", "name": "Kassir.ru · Курган", "url": "https://kurgan.kassir.ru/", "kind": "Билеты", "note": "Продажа билетов: концерты, театр, выставки", "active": True},
    {"id": "src-quicktickets", "name": "QuickTickets · Курган", "url": "https://quicktickets.ru/", "kind": "Билеты", "note": "Билеты курганских площадок: Гулливер, филармония, драма", "active": True},
    {"id": "src-dkzh-vk", "name": "ДКЖ · ВКонтакте", "url": "https://vk.com/dkzhd45", "kind": "ВКонтакте", "note": "Афиша и новости Дворца культуры железнодорожников", "venue_id": "ven-dkzh", "active": True},
    {"id": "src-dkm-vk", "name": "ДК машиностроителей · ВКонтакте", "url": "https://vk.com/dkmkurgan45", "kind": "ВКонтакте", "note": "Афиша и новости Дворца культуры машиностроителей", "venue_id": "ven-dkm", "active": True},
    {"id": "src-dkm-site", "name": "Дворец культуры машиностроителей — сайт", "url": "https://www.45dkm.ru/", "kind": "Площадка", "note": "Официальный сайт и афиша ДКМ", "venue_id": "ven-dkm", "active": True},
    {"id": "src-sovremennik-vk", "name": "Современник · ВКонтакте", "url": "https://vk.com/sovremennikkurgan", "kind": "ВКонтакте", "note": "Афиша ЦКиД «Современник»", "venue_id": "ven-sovremennik", "active": True},
    {"id": "src-sputnik-vk", "name": "Спутник · ВКонтакте", "url": "https://vk.com/club206860016", "kind": "ВКонтакте", "note": "Афиша ЦКиД «Спутник»", "venue_id": "ven-sputnik", "active": True},
    {"id": "src-cheremushki-vk", "name": "Черёмушки · ВКонтакте", "url": "https://vk.com/club194731933", "kind": "ВКонтакте", "note": "Афиша КЦ «Черёмушки»", "venue_id": "ven-cheremushki", "active": True},
    {"id": "src-gorky-vk", "name": "ДК им. Горького · ВКонтакте", "url": "https://vk.com/dk.gorky", "kind": "ВКонтакте", "note": "Афиша ДК им. Горького", "venue_id": "ven-gdk-gorkogo", "active": True},
    {"id": "src-yandex-afisha", "name": "Яндекс Афиша · Курган", "url": "https://afisha.yandex.ru/kurgan", "kind": "Афиша", "note": "Общая афиша Кургана: концерты, театр, выставки", "active": True},
    {"id": "src-afishagoroda", "name": "Афиша Города · Курган", "url": "https://kurgan.afishagoroda.ru/", "kind": "Афиша", "note": "Городской агрегатор событий", "active": True},
    {"id": "src-afisha45", "name": "Афиша45 · Курган", "url": "https://www.afisha45.ru/", "kind": "Афиша", "note": "Афиша Кургана и области", "active": True},
    {"id": "src-kassy", "name": "Kassy.ru · Курган", "url": "https://kurgan.kassy.ru/", "kind": "Билеты", "note": "Билеты на концерты и спектакли", "active": True},
    {"id": "src-morepost", "name": "MorePost · Курган", "url": "https://morepost.ru/kurgan/afisha", "kind": "Афиша", "note": "Агрегатор событий Кургана", "active": True},
    {"id": "src-yandex-dkzh", "name": "ДКЖ · Яндекс Афиша", "url": "https://afisha.yandex.ru/kurgan/concert/places/dk-zheleznodorozhnikov-kurgan/schedule", "kind": "Афиша", "note": "Афиша ДКЖ на Яндекс Афише", "venue_id": "ven-dkzh", "active": True},
    {"id": "src-yandex-dkm", "name": "ДКМ · Яндекс Афиша", "url": "https://afisha.yandex.ru/kurgan/concert/places/dvorets-kultury-mashinostroitelei/schedule", "kind": "Афиша", "note": "Афиша ДКМ на Яндекс Афише", "venue_id": "ven-dkm", "active": True},
    {"id": "src-kassy-dkzh", "name": "ДКЖ · Kassy.ru", "url": "https://kurgan.kassy.ru/venue/dvorec-kultury-zheleznodorozhnikov-5/11/", "kind": "Билеты", "note": "Билеты на мероприятия ДКЖ", "venue_id": "ven-dkzh", "active": True},
]


DEFAULT_POST_SOURCES = [
    {"id": "post-filarmonia", "name": "Филармония — афиша", "url": "https://filarmonia.ktko45.ru/klassika/", "kind": "Афиша", "note": "Программы концертов, солисты, даты", "active": True, "scope": "posts"},
    {"id": "post-drama", "name": "Театр драмы — афиша", "url": "https://drama.ktko45.ru/playbill/", "kind": "Афиша", "note": "Спектакли, премьеры, актёры", "active": True, "scope": "posts"},
    {"id": "post-komo", "name": "Музейное объединение", "url": "https://komo45.ru/", "kind": "Музей", "note": "Выставки и события музеев", "active": True, "scope": "posts"},
    {"id": "post-kodnt", "name": "КОДНТ — ВКонтакте", "url": "https://vk.com/kodnt45", "kind": "ВКонтакте", "note": "Народное творчество, концерты, фото", "active": True, "scope": "posts"},
    {"id": "post-kassir", "name": "Kassir.ru — Курган", "url": "https://kurgan.kassir.ru/", "kind": "Билеты", "note": "Цены, площадки, продажи", "active": True, "scope": "posts"},
    {"id": "post-quicktickets", "name": "QuickTickets — Курган", "url": "https://quicktickets.ru/", "kind": "Билеты", "note": "Детские спектакли и концерты", "active": True, "scope": "posts"},
    {"id": "post-gdnt", "name": "ГДНТ — ВКонтакте", "url": "https://vk.ru/publicgdntd", "kind": "ВКонтакте", "note": "Городские праздники и концерты", "active": True, "scope": "posts"},
    {"id": "post-svoboda", "name": "Бар «Свобода» — ВКонтакте", "url": "https://vk.ru/svobodakurgan", "kind": "ВКонтакте", "note": "Вечеринки, диджеи, анонсы", "active": True, "scope": "posts"},
]


class Store:
    def __init__(self, data_dir: Path, out_dir: Path):
        self.data_dir = data_dir
        self.out_dir = out_dir
        self._auto_deploy_lock = threading.Lock()
        self._auto_deploy_requested = False
        self._auto_deploy_running = False

    @property
    def venues_path(self): return self.data_dir / "venues.json"

    @property
    def events_path(self): return self.data_dir / "events.json"

    @property
    def drafts_path(self): return self.out_dir / "drafts.json"

    @property
    def rejected_path(self): return self.out_dir / "rejected.json"

    @property
    def trash_path(self): return self.out_dir / "trash.json"

    @property
    def organizers_path(self): return self.out_dir / "organizers.json"

    @property
    def venue_requests_path(self): return self.out_dir / "venue-requests.json"

    @property
    def magic_path(self): return self.out_dir / "magic-token.json"

    @property
    def notifications_path(self): return self.out_dir / "notifications.json"

    @property
    def sources_path(self): return self.out_dir / "sources.json"

    @property
    def post_sources_path(self): return self.out_dir / "post-sources.json"

    @property
    def source_checks_path(self): return self.out_dir / "source-checks.json"

    @property
    def source_groups_path(self): return self.out_dir / "source-groups.json"

    def source_groups(self) -> list[dict]:
        data = read_json(self.source_groups_path, None)
        return data.get("groups", []) if isinstance(data, dict) else []

    def sources(self, scope: str = "events") -> list[dict]:
        posts = scope == "posts"
        path = self.post_sources_path if posts else self.sources_path
        defaults = DEFAULT_POST_SOURCES if posts else DEFAULT_SOURCES
        data = read_json(path, None)
        items = data.get("items") if isinstance(data, dict) else None
        if not isinstance(items, list):
            stamp = now_iso()
            items = [{**item, "created_at": stamp, "updated_at": stamp} for item in defaults]
            write_json(path, {"items": items})
        return items

    def save_sources(self, items: list[dict], scope: str = "events") -> None:
        path = self.post_sources_path if scope == "posts" else self.sources_path
        write_json(path, {"items": items})

    def source_checks(self) -> list[dict]:
        return read_json(self.source_checks_path, {"requests": []}).get("requests", [])

    def save_source_checks(self, items: list[dict]) -> None:
        # история не нужна: оставляем только незавершённые и последние 50 завершённых
        active = [r for r in items if r.get("status") in ("queued", "running")]
        done = [r for r in items if r.get("status") not in ("queued", "running")][-50:]
        write_json(self.source_checks_path, {"requests": active + done})

    def queue_source_check(self, source_id: str, scope: str, user: dict | None = None,
                           target: str = "") -> dict:
        scope = "posts" if scope == "posts" else "events"
        source_id = (source_id or "all").strip() or "all"
        items = self.sources(scope)
        if source_id != "all" and not any(s.get("id") == source_id for s in items):
            raise ValueError("источник не найден")
        requests = self.source_checks()
        existing = next((r for r in requests if r.get("source_id") == source_id
                         and r.get("scope") == scope and r.get("status") in ("queued", "running")), None)
        if existing:
            return existing

        def is_quicktickets(source: dict) -> bool:
            return (source.get("id") == "src-quicktickets"
                    or "quicktickets.ru" in (source.get("url") or "").lower())

        if target:
            main_target = "local" if target == "local" else "server"
        elif source_id == "all":
            main_target = "server"
        else:
            found = next((s for s in items if s.get("id") == source_id), {})
            main_target = "local" if is_quicktickets(found) else "server"

        stamp = now_iso()
        request = {
            "id": f"chk-{secrets.token_hex(4)}",
            "source_id": source_id,
            "scope": scope,
            "target": main_target,
            "status": "queued",
            "requested_at": stamp,
            "requested_by": (user or {}).get("login", "system"),
        }
        requests.append(request)
        affected = {source_id} if source_id != "all" else {"all"}

        # Проверка «всех» не должна терять QuickTickets: его может выполнить
        # только компьютер, где есть незаблокированный доступ к сайту.
        if source_id == "all" and scope == "events":
            qt = next((s for s in items if is_quicktickets(s)), None)
            if qt and not any(r.get("source_id") == qt.get("id") and r.get("scope") == scope
                              and r.get("status") in ("queued", "running") for r in requests):
                extra = {
                    "id": f"chk-{secrets.token_hex(4)}",
                    "source_id": qt.get("id"),
                    "scope": scope,
                    "target": "local",
                    "status": "queued",
                    "requested_at": stamp,
                    "requested_by": (user or {}).get("login", "system"),
                }
                requests.append(extra)
                affected.add(qt.get("id"))

        self.save_source_checks(requests)
        for source in items:
            if source.get("id") in affected or source_id == "all" or source.get("id") == source_id:
                source["last_check_status"] = "queued"
                source["last_check_requested"] = stamp
        self.save_sources(items, scope)
        self.log("source_check_queue", {"source_id": source_id, "scope": scope, "target": main_target}, user)
        return request

    def next_source_check(self, target: str = "server") -> dict | None:
        target = "local" if target == "local" else "server"
        requests = self.source_checks()
        request = next((r for r in requests if r.get("status") == "queued"
                        and (r.get("target") or "server") == target), None)
        if not request:
            return None
        request["status"] = "running"
        request["started_at"] = now_iso()
        self.save_source_checks(requests)
        scope = request.get("scope", "events")
        items = self.sources(scope)
        for source in items:
            if request.get("source_id") == "all" or source.get("id") == request.get("source_id"):
                source["last_check_status"] = "running"
        self.save_sources(items, scope)
        return request

    def finish_source_check(self, request_id: str, status: str, note: str, user: dict | None = None) -> dict:
        requests = self.source_checks()
        request = next((r for r in requests if r.get("id") == request_id), None)
        if not request:
            raise ValueError("запрос проверки не найден")
        stamp = now_iso()
        request["status"] = "done"
        request["finished_at"] = stamp
        request["result"] = status
        request["note"] = (note or "")[:500]
        self.save_source_checks(requests)
        scope = request.get("scope", "events")
        items = self.sources(scope)
        for source in items:
            if request.get("source_id") == "all" or source.get("id") == request.get("source_id"):
                source["last_checked"] = stamp
                source["last_check_status"] = status
                source["last_check_note"] = (note or "")[:300]
        self.save_sources(items, scope)
        self.log("source_check_result", {"request_id": request_id, "source_id": request.get("source_id"),
                                         "status": status, "note": (note or "")[:300]}, user)
        return request

    @property
    def upload_dir(self) -> Path:
        path = Path(os.environ.get("AFISHA_UPLOAD_DIR") or self.out_dir / "uploads")
        path.mkdir(parents=True, exist_ok=True)
        return path

    @property
    def public_url(self) -> str:
        return (os.environ.get("AFISHA_PUBLIC_URL") or "").rstrip("/")

    def notifications(self, login: str = "") -> list[dict]:
        items = read_json(self.notifications_path, {"items": []})["items"]
        if login:
            items = [i for i in items if i.get("login") == login]
        return items

    def add_notification(self, login: str, text: str, meta: dict | None = None) -> None:
        if not login:
            return
        items = self.notifications()
        items.append({
            "id": "nt-" + secrets.token_hex(4),
            "login": login,
            "text": text,
            "created_at": now_iso(),
            "read": False,
            **(meta or {}),
        })
        write_json(self.notifications_path, {"items": items[-2000:]})

    def mark_notifications_read(self, login: str, notification_id: str = "") -> int:
        items = self.notifications()
        changed = 0
        for item in items:
            if item.get("login") != login or item.get("read"):
                continue
            if notification_id and item.get("id") != notification_id:
                continue
            item["read"] = True
            changed += 1
        if changed:
            write_json(self.notifications_path, {"items": items})
        return changed

    def magic_user(self, token: str) -> dict | None:
        """Временный вход по ссылке: токен с датой окончания."""
        if not token:
            return None
        try:
            data = read_json(self.magic_path, {})
        except Exception:  # noqa: BLE001
            return None
        if not data or not hmac.compare_digest(str(data.get("token", "")), token):
            return None
        try:
            expires = datetime.fromisoformat(data.get("expires") or "")
        except ValueError:
            return None
        if expires.tzinfo is None:
            expires = expires.replace(tzinfo=timezone.utc)
        if datetime.now(timezone.utc) > expires:
            return None
        return {"login": "link", "name": "Вход по ссылке", "role": "admin"}

    def venue_requests(self) -> list[dict]:
        return read_json(self.venue_requests_path, {"requests": []})["requests"]

    def save_venue_requests(self, items: list[dict]) -> None:
        write_json(self.venue_requests_path, {"requests": items})

    @staticmethod
    def organizer_venues(record: dict) -> list[str]:
        venues = record.get("venue_ids") or []
        if not venues and record.get("venue_id"):
            venues = [record["venue_id"]]
        return venues

    @property
    def log_path(self): return self.out_dir / "admin-log.jsonl"

    def organizers(self) -> list[dict]:
        return read_json(self.organizers_path, {"organizers": []})["organizers"]

    def save_organizers(self, items: list[dict]) -> None:
        write_json(self.organizers_path, {"organizers": items})

    def add_draft(self, record: dict, user: dict | None = None) -> dict:
        with LOCK:
            drafts = self.drafts()
            drafts = [d for d in drafts if d["id"] != record["id"]]
            drafts.append(record)
            write_json(self.drafts_path, {"generated_at": now_iso(), "count": len(drafts), "events": drafts})
        self.log("org_submit", {"id": record["id"], "venue_id": record.get("venue_id")}, user)
        return record

    def upsert_venue(self, fields: dict) -> dict:
        from copy import deepcopy

        venues_file = self.venues_path
        data = read_json(venues_file, {"venues": []})
        venues = data["venues"]

        slug = (fields.get("id") or "").strip().lower()
        name = (fields.get("name") or "").strip()
        address = (fields.get("address") or "").strip()
        if not name or not address:
            raise ValueError("нужны название и адрес")
        if not slug:
            slug = "ven-" + re.sub(r"[^a-z0-9]+", "-", translit(name)).strip("-")[:24]
        if not slug.startswith("ven-"):
            slug = "ven-" + slug

        try:
            lat = float(fields.get("lat"))
            lng = float(fields.get("lng"))
        except (TypeError, ValueError):
            raise ValueError("нужны координаты (широта и долгота)")

        record = next((v for v in venues if v["id"] == slug), None)
        if record is None:
            record = {"id": slug}
            venues.append(record)

        record.update({
            "name": name,
            "short_name": (fields.get("short_name") or name).strip(),
            "map_label": (fields.get("short_name") or name).strip(),
            "address": address,
            "lat": lat,
            "lng": lng,
            "kind": fields.get("kind") or record.get("kind") or "venue",
            "kind_label": fields.get("kind_label") or record.get("kind_label") or "Площадка",
            "phone": fields.get("phone") or record.get("phone") or "",
            "site_url": fields.get("site_url") or record.get("site_url") or "",
        })
        if fields.get("hours"):
            record["hours"] = fields["hours"].strip()
            record["hours_short"] = fields.get("hours_short") or fields["hours"].strip()
        if fields.get("office_hours"):
            record["office_hours"] = fields["office_hours"].strip()
        if "logo_url" in fields:
            record["logo_url"] = (fields.get("logo_url") or "").strip()[:500]
        if "description" in fields:
            record["description"] = (fields.get("description") or "").strip()
        if "default_age_limit" in fields:
            record["default_age_limit"] = (fields.get("default_age_limit") or "").strip()[:10]
        if not record.get("route_url"):
            record["route_url"] = f"https://yandex.ru/maps/?rtext=~{lat},{lng}&rtt=auto"

        write_json(venues_file, {"venues": venues})
        return record

    def venues(self) -> list[dict]:
        return read_json(self.venues_path, {"venues": []})["venues"]

    def published(self) -> list[dict]:
        return read_json(self.events_path, {"events": []})["events"]

    def drafts(self) -> list[dict]:
        return read_json(self.drafts_path, {"events": []})["events"]

    def trash_items(self) -> list[dict]:
        return read_json(self.trash_path, {"items": []})["items"]

    def save_trash(self, items: list[dict]) -> None:
        write_json(self.trash_path, {"items": items})

    def trash_view(self) -> list[dict]:
        now = datetime.now(timezone.utc)
        items = []
        for item in self.trash_items():
            try:
                added = datetime.fromisoformat(item.get("rejected_at") or "")
                spent = (now - added).days
            except ValueError:
                spent = 0
            record = dict(item.get("event") or {})
            record["trash_rejected_at"] = item.get("rejected_at")
            record["trash_days_left"] = max(0, 7 - spent)
            record["trash_by"] = item.get("rejected_by")
            record["trash_reason"] = item.get("reason") or ""
            items.append(record)
        items.sort(key=lambda e: e.get("trash_rejected_at") or "", reverse=True)
        return items

    def purge_trash(self, days: int = 7) -> int:
        """Удаляет из корзины всё, что лежит дольше указанного срока."""
        items = self.trash_items()
        now = datetime.now(timezone.utc)
        kept, removed = [], 0
        for item in items:
            try:
                added = datetime.fromisoformat(item.get("rejected_at") or "")
            except ValueError:
                kept.append(item)
                continue
            if (now - added).days >= days:
                removed += 1
            else:
                kept.append(item)
        if removed:
            self.save_trash(kept)
        return removed

    def rejected(self) -> set[str]:
        return set(read_json(self.rejected_path, {"ids": []})["ids"])

    def deploy(self, user: dict | None = None) -> dict:
        """Собирает data.js и выкладывает сайт на сервер."""
        project = self.events_path.parent.parent.parent
        host = os.environ.get("AFISHA_HOST", "85.198.101.95")
        domain = os.environ.get("AFISHA_DOMAIN", "85.198.101.95.nip.io")

        local_only = os.environ.get("AFISHA_DEPLOY_LOCAL") == "1"
        build_script = Path(__file__).resolve().parent / "build_data.py"
        if not build_script.exists():
            build_script = project / "tools" / "build_data.py"

        steps = []
        build = subprocess.run(
            [sys.executable, "-X", "utf8", str(build_script)],
            cwd=str(project), capture_output=True, text=True, timeout=180,
        )
        steps.append({"step": "сборка данных", "ok": build.returncode == 0,
                      "tail": (build.stdout or build.stderr or "").strip().splitlines()[-3:]})
        if build.returncode != 0:
            self.log("deploy", {"ok": False, "step": "build"}, user)
            return {"ok": False, "steps": steps}
        if local_only:
            self.log("deploy", {"ok": True, "mode": "local"}, user)
            return {"ok": True, "url": f"https://{domain}/", "steps": steps}

        publish = subprocess.run(
            [sys.executable, "-X", "utf8", str(project / "tools" / "deploy" / "publish.py"),
             "--host", host, "--domain", domain],
            cwd=str(project), capture_output=True, text=True, timeout=600,
        )
        steps.append({"step": "выкладка на сайт", "ok": publish.returncode == 0,
                      "tail": (publish.stdout or publish.stderr or "").strip().splitlines()[-4:]})
        ok = publish.returncode == 0
        self.log("deploy", {"ok": ok, "host": host}, user)
        return {"ok": ok, "url": f"https://{domain}/", "steps": steps}

    def schedule_deploy(self, user: dict | None = None) -> None:
        """Пересобрать data.js после изменения афиши, не задерживая запрос."""
        with self._auto_deploy_lock:
            self._auto_deploy_requested = True
            if self._auto_deploy_running:
                return
            self._auto_deploy_running = True
        threading.Thread(target=self._auto_deploy_worker, args=(user,), daemon=True).start()

    def _auto_deploy_worker(self, user: dict | None = None) -> None:
        while True:
            time.sleep(1)
            with self._auto_deploy_lock:
                if not self._auto_deploy_requested:
                    self._auto_deploy_running = False
                    return
                self._auto_deploy_requested = False
            try:
                self.deploy(user)
            except Exception as exc:  # noqa: BLE001
                self.log("deploy_error", {"error": f"{type(exc).__name__}: {exc}"[:300]}, user)

    def stats(self) -> dict:
        """Статистика просмотров и кликов с сервиса аналитики (если настроен)."""
        url = (os.environ.get("AFISHA_ANALYTICS_URL") or "").rstrip("/")
        token = os.environ.get("AFISHA_ANALYTICS_TOKEN") or os.environ.get("ANALYTICS_TOKEN") or ""
        if not url or not token:
            return {"configured": False, "events": [], "total_views": 0, "total_clicks": 0}
        try:
            with urlopen(Request(f"{url}/api/stats?token={quote(token)}", headers={"User-Agent": "AfishaAdmin/1.0"}),
                         timeout=15) as resp:
                data = json.loads(resp.read().decode("utf-8"))
            data["configured"] = True
            return data
        except Exception as exc:  # noqa: BLE001
            return {"configured": True, "error": f"{type(exc).__name__}: {exc}"[:200], "events": []}

    def state(self) -> dict:
        self.purge_trash()
        venues = self.venues()
        venue_ids = {v["id"] for v in venues}
        published = [e for e in self.published() if e.get("status", "published") == "published"]
        published_ids = {e["id"] for e in published}
        rejected = self.rejected()
        drafts = [d for d in self.drafts() if d["id"] not in published_ids and d["id"] not in rejected]
        drafts.sort(key=lambda e: e.get("date_start") or "")
        return {
            "venues": venues,
            "published": sorted(published, key=lambda e: e.get("date_start") or ""),
            "drafts": drafts,
            "trash": self.trash_view(),
            "counts": {
                "published": len(published),
                "drafts": len(drafts),
                "rejected": len(rejected),
                "trash": len(self.trash_items()),
                "venues": len(venues),
                "unknown_venues": sorted({e["venue_id"] for e in published if e["venue_id"] not in venue_ids}),
            },
            "generated_at": now_iso(),
        }

    def log(self, action: str, payload: dict, user: dict | None = None) -> None:
        entry = {"ts": now_iso(), "action": action, "user": (user or {}).get("login", "system"), **payload}
        self.out_dir.mkdir(parents=True, exist_ok=True)
        with self.log_path.open("a", encoding="utf-8") as fh:
            fh.write(json.dumps(entry, ensure_ascii=False) + "\n")

    def _clean(self, fields: dict) -> dict:
        out = {}
        for key in EDITABLE:
            if key not in fields:
                continue
            value = fields[key]
            if key in ("price_min", "price_max"):
                try:
                    value = int(value) if value not in (None, "", "—") else None
                except (TypeError, ValueError):
                    raise ValueError(f"{key}: ожидается число")
            elif key == "is_free":
                value = bool(value)
            elif key in ("tags", "genres"):
                if isinstance(value, str):
                    value = [t.strip() for t in value.split(",") if t.strip()]
                value = [str(t).strip() for t in (value or []) if str(t).strip()]
            elif key == "performers":
                rows = value
                if isinstance(value, str):
                    rows = [line.split("|") for line in value.splitlines() if line.strip()]
                cleaned = []
                for row in (rows or [])[:20]:
                    if isinstance(row, dict):
                        name = str(row.get("name") or "").strip()
                        role = str(row.get("role") or "").strip()
                        genre = str(row.get("genre") or "").strip()
                        note = str(row.get("note") or "").strip()
                    else:
                        parts = [str(p).strip() for p in row]
                        parts += [""] * (4 - len(parts))
                        name, role, genre, note = parts[:4]
                    if not name:
                        continue
                    cleaned.append({"name": name[:120], "role": role[:120],
                                    "genre": genre[:80], "note": note[:300]})
                value = cleaned
            elif isinstance(value, str):
                value = value.strip() or None
            out[key] = value
        if "date_start" in out and out["date_start"]:
            try:
                datetime.fromisoformat(str(out["date_start"]).replace(" ", "T"))
            except ValueError:
                raise ValueError("дата должна быть в формате ISO, например 2026-12-20T18:00:00+05:00")
        return out

    @staticmethod
    def _validate_record(record: dict) -> None:
        """Проверяет запись целиком — важно при частичном обновлении одного поля."""
        if not record.get("title"):
            raise ValueError("название не может быть пустым")
        pmin, pmax = record.get("price_min"), record.get("price_max")
        if pmin is not None and pmax is not None and pmin > pmax:
            raise ValueError("цена «от» больше цены «до»")
        if record.get("is_free") and pmin not in (None, 0):
            raise ValueError("у бесплатного события не должно быть цены")

    def default_age_for_venue(self, venue_id: str) -> str:
        """Возраст по умолчанию из настроек площадки (например, 18+ для баров)."""
        venue = next((v for v in self.venues() if v.get("id") == venue_id), None)
        return (venue or {}).get("default_age_limit") or ""

    def update(self, event_id: str, fields: dict, user: dict | None = None) -> dict:
        clean = self._clean(fields)
        with LOCK:
            published = self.published()
            for record in published:
                if record["id"] == event_id:
                    self._validate_record({**record, **clean})
                    record.update(clean)
                    if not record.get("age_limit"):
                        record["age_limit"] = self.default_age_for_venue(record.get("venue_id") or "") or None
                    record["updated_at"] = now_iso()
                    write_json(self.events_path, {"generated_at": now_iso(), "city": "Курган",
                                                  "count": len(published), "events": published})
                    self.log("update", {"id": event_id, "fields": list(clean)}, user)
                    return record
            drafts = self.drafts()
            for record in drafts:
                if record["id"] == event_id:
                    self._validate_record({**record, **clean})
                    record.update(clean)
                    if not record.get("age_limit"):
                        record["age_limit"] = self.default_age_for_venue(record.get("venue_id") or "") or None
                    record["updated_at"] = now_iso()
                    write_json(self.drafts_path, {"generated_at": now_iso(), "count": len(drafts),
                                                  "events": drafts})
                    self.log("update_draft", {"id": event_id, "fields": list(clean)}, user)
                    return record
        raise KeyError(f"событие {event_id} не найдено")

    def notify_venue(self, record: dict) -> None:
        """Сообщает площадке, что её заявка опубликована (если настроен канал)."""
        url = (os.environ.get("AFISHA_ANALYTICS_URL") or "").rstrip("/")
        token = os.environ.get("AFISHA_ANALYTICS_TOKEN") or ""
        if not (url and token):
            return
        if record.get("source") != "organizer":
            return
        text = (
            f"Ваше событие опубликовано в афише: {record.get('title')} · "
            f"{(record.get('date_start') or '')[:16]}. "
            f"Смотреть: https://85.198.101.95.nip.io/#/event/{record.get('id')}"
        )
        try:
            payload = json.dumps({"venue_id": record.get("venue_id"), "text": text}).encode()
            req = Request(f"{url}/api/notify-venue", data=payload, method="POST",
                          headers={"Content-Type": "application/json", "X-Admin-Token": token})
            urlopen(req, timeout=8).read()
        except Exception as exc:  # noqa: BLE001
            print("уведомление площадке не отправлено:", type(exc).__name__, flush=True)

    def notify_message(self, venue_id: str, text: str) -> dict:
        """Отправляет сообщение площадке через сервис уведомлений."""
        url = (os.environ.get("AFISHA_ANALYTICS_URL") or "").rstrip("/")
        token = os.environ.get("AFISHA_ANALYTICS_TOKEN") or ""
        if not (url and token):
            return {"sent": False, "reason": "сервис уведомлений не настроен"}
        try:
            payload = json.dumps({"venue_id": venue_id, "text": text}).encode()
            req = Request(f"{url}/api/notify-venue", data=payload, method="POST",
                          headers={"Content-Type": "application/json", "X-Admin-Token": token})
            with urlopen(req, timeout=10) as resp:
                return json.loads(resp.read().decode("utf-8"))
        except Exception as exc:  # noqa: BLE001
            return {"sent": False, "reason": f"{type(exc).__name__}: {exc}"[:160]}

    def set_status(self, event_id: str, status: str, user: dict | None = None, reason: str = "") -> dict:
        if status not in ("published", "rejected", "draft"):
            raise ValueError("status: published | rejected | draft")
        with LOCK:
            published = self.published()
            published_ids = {e["id"] for e in published}
            drafts = self.drafts()
            rejected = self.rejected()

            if status == "rejected":
                record = next((e for e in drafts if e["id"] == event_id), None) or \
                         next((e for e in published if e["id"] == event_id), None) or \
                         {"id": event_id, "title": "удалённая запись"}
                rejected.add(event_id)
                drafts = [d for d in drafts if d["id"] != event_id]
                published = [e for e in published if e["id"] != event_id]

                items = [i for i in self.trash_items() if (i.get("event") or {}).get("id") != event_id]
                items.append({
                    "event": record,
                    "rejected_at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
                    "rejected_by": (user or {}).get("login") or "service",
                    "reason": (reason or "").strip() or "не указана",
                })
                self.save_trash(items)

                write_json(self.rejected_path, {"ids": sorted(rejected)})
                write_json(self.drafts_path, {"generated_at": now_iso(), "count": len(drafts), "events": drafts})
                write_json(self.events_path, {"generated_at": now_iso(), "city": "Курган",
                                              "count": len(published), "events": published})
                self.log("reject", {"id": event_id}, user)
                self.add_notification(record.get("submitted_by") or "",
                                      f"Событие «{record.get('title') or event_id}» отклонено администратором", 
                                      {"event_id": event_id, "status": "rejected"})
                return {"id": event_id, "status": "rejected", "trash": len(items)}

            if status == "draft":
                items = self.trash_items()
                kept = [i for i in items if (i.get("event") or {}).get("id") != event_id]
                trashed = next((i.get("event") for i in items
                                if (i.get("event") or {}).get("id") == event_id), None)
                if len(kept) != len(items):
                    self.save_trash(kept)
                    rejected.discard(event_id)
                    write_json(self.rejected_path, {"ids": sorted(rejected)})

                # запись была в корзине — возвращаем её в черновики
                if trashed and all(d["id"] != event_id for d in drafts):
                    restored = dict(trashed)
                    restored["status"] = "draft"
                    drafts.append(restored)
                    write_json(self.drafts_path, {"generated_at": now_iso(), "count": len(drafts),
                                                  "events": drafts})
                    self.log("restore", {"id": event_id}, user)
                    return {"id": event_id, "status": "draft", "restored": True}

                record = next((e for e in published if e["id"] == event_id), None)
                if record:
                    published = [e for e in published if e["id"] != event_id]
                    record["status"] = "draft"
                    drafts.append(record)
                    write_json(self.events_path, {"generated_at": now_iso(), "city": "Курган",
                                                  "count": len(published), "events": published})
                    write_json(self.drafts_path, {"generated_at": now_iso(), "count": len(drafts), "events": drafts})
                rejected.discard(event_id)
                write_json(self.rejected_path, {"ids": sorted(rejected)})
                self.log("to_draft", {"id": event_id}, user)
                if record and record.get("submitted_by"):
                    self.add_notification(record["submitted_by"],
                                          f"Событие «{record.get('title') or event_id}» вернули в черновики",
                                          {"event_id": event_id, "status": "draft"})
                return {"id": event_id, "status": "draft"}

            if event_id in published_ids:
                return {"id": event_id, "status": "published"}
            record = next((d for d in drafts if d["id"] == event_id), None)
            if record is None:
                raise KeyError(f"событие {event_id} не найдено")
            record = dict(record)
            record["status"] = "published"
            record["updated_at"] = now_iso()
            published.append(record)
            drafts = [d for d in drafts if d["id"] != event_id]
            rejected.discard(event_id)
            write_json(self.events_path, {"generated_at": now_iso(), "city": "Курган",
                                          "count": len(published), "events": published})
            write_json(self.drafts_path, {"generated_at": now_iso(), "count": len(drafts), "events": drafts})
            write_json(self.rejected_path, {"ids": sorted(rejected)})
            self.log("publish", {"id": event_id}, user)
            if record.get("submitted_by"):
                self.add_notification(record["submitted_by"],
                                      f"Событие «{record.get('title') or event_id}» опубликовано в афише",
                                      {"event_id": event_id, "status": "published"})
            self.notify_venue(record)
            return record

    def create(self, fields: dict, user: dict | None = None) -> dict:
        clean = self._clean(fields)
        if not clean.get("title"):
            raise ValueError("нужно название")
        if not clean.get("date_start"):
            raise ValueError("нужна дата и время")
        if not clean.get("venue_id"):
            raise ValueError("нужна площадка")
        if clean["venue_id"] not in {v["id"] for v in self.venues()}:
            raise ValueError(f"неизвестная площадка: {clean['venue_id']}")
        self._validate_record(clean)
        with LOCK:
            published = self.published()
            record = {
                "id": f"ev-manual-{secrets.token_hex(4)}",
                "genre": clean.get("genre") or "Событие",
                "hall": clean.get("hall"),
                "price_min": clean.get("price_min"),
                "price_max": clean.get("price_max"),
                "is_free": bool(clean.get("is_free")),
                "age_limit": clean.get("age_limit"),
                "description": clean.get("description"),
                "image_url": clean.get("image_url"),
                "ticket_url": clean.get("ticket_url"),
                "ticket_partner": clean.get("ticket_partner"),
                "source": "manual",
                "source_url": clean.get("source_url"),
                "tags": clean.get("tags") or [],
                "status": "published",
                "created_at": now_iso(),
                "updated_at": now_iso(),
                **{k: v for k, v in clean.items() if k in ("title", "date_start", "venue_id")},
            }
            published.append(record)
            write_json(self.events_path, {"generated_at": now_iso(), "city": "Курган",
                                          "count": len(published), "events": published})
            self.log("create", {"id": record["id"], "title": record["title"]}, user)
            return record

    def export(self, user: dict | None = None) -> str:
        out = self.out_dir / f"admin-{datetime.now(TZ):%Y-%m-%d-%H%M}.xlsx"
        env = {**os.environ,
               "AFISHA_DATA_DIR": str(self.data_dir),
               "AFISHA_OUT_DIR": str(self.out_dir)}
        result = subprocess.run(
            [sys.executable, "-X", "utf8", str(ROOT / "admin.py"), "export", "--file", str(out)],
            capture_output=True, text=True, env=env, timeout=120,
        )
        if result.returncode != 0:
            raise RuntimeError((result.stderr or result.stdout).strip()[:400])
        self.log("export", {"file": out.name}, user)
        return str(out)


# ── API ───────────────────────────────────────────────────

class Api:
    def __init__(self, store: Store, auth: Auth, legacy_token: str | None):
        self.store = store
        self.auth = auth
        self.legacy_token = legacy_token

    def authenticate(self, token: str) -> dict | None:
        if self.legacy_token and token and hmac.compare_digest(token, self.legacy_token):
            return {"login": "service", "name": "Сервисный доступ", "role": "service"}
        return (self.store.magic_user(token)
                or self.auth.session(token)
                or self.auth.org_session(token))

    def is_admin(self, user: dict | None) -> bool:
        return bool(user) and user.get("role") in ("admin", "service")

    def import_drafts(self, body: dict, user: dict) -> tuple[int, dict]:
        """Импорт черновиков из внешнего сборщика (ВК и т.п.) в админку."""
        items = body.get("events")
        if not isinstance(items, list):
            return 400, {"error": "нужен список events"}
        source = str(body.get("source") or "vk").strip()[:40] or "vk"
        drafts = self.store.drafts()
        replace_source = bool(body.get("replace_source"))
        removed = 0
        if replace_source:
            before = len(drafts)
            drafts = [d for d in drafts if str(d.get("source") or "") != source]
            removed = before - len(drafts)
        published = self.store.published()
        known_ids = {d.get("id") for d in drafts} | {e.get("id") for e in published}
        known_keys = {(str(d.get("title") or "").strip().lower(),
                       str(d.get("date_start") or "")[:16],
                       d.get("venue_id")) for d in [*drafts, *published]}
        known_content = {event_content_key(d) for d in [*drafts, *published]}
        known_content.discard("")
        accepted = []
        skipped = []
        for item in items[:500]:
            if not isinstance(item, dict):
                continue
            title = str(item.get("title") or "").strip()[:200]
            date_start = str(item.get("date_start") or "").strip()[:40]
            venue_id = str(item.get("venue_id") or "").strip()
            if not title or not date_start or not venue_id:
                skipped.append({"id": item.get("id"), "reason": "нет названия, даты или площадки"})
                continue
            eid = str(item.get("id") or "").strip() or f"ev-import-{secrets.token_hex(4)}"
            key = (title.lower(), date_start[:16], venue_id)
            content_key = event_content_key({**item, "title": title, "date_start": date_start, "venue_id": venue_id})
            if eid in known_ids or (source != "review" and key in known_keys) \
                    or (source != "review" and content_key and content_key in known_content):
                skipped.append({"id": eid, "reason": "уже есть"})
                continue
            record = dict(item)
            record["id"] = eid
            record["title"] = title
            record["date_start"] = date_start
            record["venue_id"] = venue_id
            record["status"] = "draft"
            record["source"] = str(item.get("source") or source)[:40]
            if not record.get("age_limit"):
                record["age_limit"] = self.store.default_age_for_venue(venue_id) or None
            record.setdefault("review_reason", "из ВК" if source == "vk" else f"из {source}")
            record["imported_at"] = now_iso()
            drafts.append(record)
            accepted.append(eid)
            known_ids.add(eid)
            known_keys.add(key)
            if content_key:
                known_content.add(content_key)
        with LOCK:
            write_json(self.store.drafts_path, {"generated_at": now_iso(), "count": len(drafts),
                                                "events": drafts})
        self.store.log("import_drafts", {"source": source, "accepted": len(accepted),
                                         "skipped": len(skipped), "removed": removed}, user)
        return 200, {"ok": True, "accepted": len(accepted), "skipped": skipped,
                     "removed": removed, "total": len(drafts)}

    def suggest(self, body: dict) -> tuple[int, dict]:
        """Публичная предложка: заявка от жителя попадает в черновики на проверку."""
        title = str(body.get("title") or "").strip()[:200]
        date_start = str(body.get("date_start") or "").strip()[:40]
        venue_id = str(body.get("venue_id") or "").strip()
        if not title or not date_start or not venue_id:
            return 400, {"error": "нужны название, дата и площадка"}
        if not any(v["id"] == venue_id for v in self.store.venues()):
            return 400, {"error": "выберите площадку из списка"}
        try:
            dt = datetime.fromisoformat(date_start.replace(" ", "T"))
        except ValueError:
            return 400, {"error": "дата в формате 2026-12-20T18:00"}
        if dt.tzinfo is None:
            dt = dt.replace(tzinfo=timezone(timedelta(hours=5)))
        if dt.timestamp() < time.time() - 6 * 3600:
            return 400, {"error": "это событие уже прошло"}
        author = str(body.get("author_name") or "").strip()[:80]
        contact = str(body.get("author_contact") or "").strip()[:120]
        drafts = self.store.drafts()
        published = self.store.published()
        for item in [*drafts, *published]:
            if (item.get("title") or "").strip().lower() == title.lower() \
                    and (item.get("date_start") or "")[:10] == dt.date().isoformat() \
                    and item.get("venue_id") == venue_id:
                return 409, {"error": "такое событие уже есть в афише или на проверке"}
        def num(key):
            value = body.get(key)
            try:
                return int(value) if value not in (None, "") else None
            except (TypeError, ValueError):
                return None
        record = {
            "id": f"ev-suggest-{secrets.token_hex(4)}",
            "title": title,
            "genre": str(body.get("genre") or "Событие").strip()[:80] or "Событие",
            "genres": [],
            "date_start": dt.isoformat(timespec="seconds"),
            "venue_id": venue_id,
            "hall": (str(body.get("hall") or "").strip() or None),
            "price_min": num("price_min"), "price_max": num("price_max"),
            "is_free": bool(body.get("is_free")),
            "age_limit": (str(body.get("age_limit") or "").strip() or None),
            "description": (str(body.get("description") or "").strip()[:4000] or None),
            "ticket_url": (str(body.get("ticket_url") or "").strip() or None),
            "image_url": (str(body.get("image_url") or "").strip() or None),
            "source": "suggest",
            "source_url": (str(body.get("source_url") or "").strip() or None),
            "tags": [],
            "status": "draft",
            "review_reason": "предложено жителем",
            "review_note": f"{author or 'без имени'}{' · ' + contact if contact else ''}",
            "submitted_by": author,
            "author_name": author,
            "author_contact": contact,
            "submitted_at": now_iso(),
            "created_at": now_iso(),
        }
        with LOCK:
            drafts.append(record)
            write_json(self.store.drafts_path, {"generated_at": now_iso(), "count": len(drafts),
                                                "events": drafts})
        self.store.log("suggest", {"id": record["id"], "title": title,
                                   "venue_id": venue_id, "author": author}, None)
        return 200, {"ok": True, "id": record["id"]}

    def register_organizer(self, body: dict) -> tuple[int, dict]:
        venue_id = (body.get("venue_id") or "").strip()
        org_name = (body.get("org_name") or "").strip()
        contact = (body.get("contact") or "").strip()
        login = (body.get("login") or "").strip().lower()
        password = body.get("password") or ""

        if not venue_id or not any(v["id"] == venue_id for v in self.store.venues()):
            return 400, {"error": "выберите площадку из списка"}
        if len(org_name) < 3:
            return 400, {"error": "укажите название организации"}
        if len(contact) < 5:
            return 400, {"error": "укажите контакт: телефон или почту"}
        if len(login) < 3 or not re.fullmatch(r"[a-z0-9._-]+", login):
            return 400, {"error": "логин: минимум 3 символа, латиница, цифры, точка или дефис"}
        if len(password) < 8:
            return 400, {"error": "пароль минимум 8 символов"}

        organizers = self.store.organizers()
        if any(o["login"] == login for o in organizers):
            return 409, {"error": "такой логин уже занят"}
        if any(u["login"] == login for u in self.auth.users()):
            return 409, {"error": "такой логин уже занят"}

        record = {
            "id": "org-" + secrets.token_hex(4),
            "venue_id": venue_id,
            "venue_ids": [venue_id],
            "org_name": org_name,
            "contact": contact,
            "login": login,
            "hash": self.auth.hash_password(password),
            "status": "pending",
            "created_at": now_iso(),
        }
        organizers.append(record)
        self.store.save_organizers(organizers)
        self.store.log("org_register", {"venue_id": venue_id, "login": login}, None)
        return 200, {"ok": True, "status": "pending",
                     "message": "Заявка отправлена. Администратор проверит её и откроет доступ."}

    def org_state(self, user: dict, venue_id: str = "") -> tuple[int, dict]:
        login = user["login"]
        record = next((o for o in self.store.organizers() if o["login"] == login), None)
        if not record:
            return 404, {"error": "организация не найдена"}

        mine = self.store.organizer_venues(record)
        current = venue_id if venue_id in mine else (mine[0] if mine else "")

        venues = []
        for vid in mine:
            v = next((item for item in self.store.venues() if item["id"] == vid), None)
            if v:
                venues.append({"id": v["id"], "name": v.get("short_name") or v["name"], "address": v.get("address", "")})

        venue = next((v for v in self.store.venues() if v["id"] == current), None)
        drafts = [d for d in self.store.drafts()
                  if d.get("venue_id") == current and d.get("submitted_by") == login]
        published = [e for e in self.store.published() if e.get("venue_id") == current]
        rejected = []
        for tr in self.store.trash_items():
            ev = tr.get("event") or {}
            if ev.get("venue_id") != current:
                continue
            if ev.get("submitted_by") != login:
                continue
            row = dict(ev)
            row["reject_reason"] = tr.get("reason") or ""
            row["rejected_at"] = tr.get("rejected_at")
            rejected.append(row)
        rejected.sort(key=lambda e: e.get("rejected_at") or "", reverse=True)

        pending_requests = [r for r in self.store.venue_requests()
                            if r.get("login") == login and r.get("status") == "pending"]
        return 200, {
            "organizer": {"login": login, "org_name": record["org_name"], "status": record["status"],
                          "venue_id": current},
            "venues": venues,
            "current_venue": current,
            "venue_requests": [{"venue_id": r["venue_id"], "status": r["status"]} for r in pending_requests],
            "venue": {"id": venue["id"], "name": venue["name"], "short_name": venue.get("short_name", ""),
                      "address": venue.get("address", ""), "hours": venue.get("hours", ""),
                      "office_hours": venue.get("office_hours", ""), "phone": venue.get("phone", ""),
                      "site_url": venue.get("site_url", ""), "description": venue.get("description", ""),
                      "logo_url": venue.get("logo_url", "")} if venue else None,
            "notifications": sorted(self.store.notifications(login), key=lambda n: n.get("created_at") or "", reverse=True)[:20],
            "unread": len([n for n in self.store.notifications(login) if not n.get("read")]),
            "submissions": sorted(drafts, key=lambda e: e.get("created_at") or "", reverse=True)[:50],
            "rejected": rejected[:50],
            "published": sorted(published, key=lambda e: e.get("date_start") or "")[:50],
        }

    def org_available_venues(self, user: dict) -> tuple[int, dict]:
        record = next((o for o in self.store.organizers() if o["login"] == user["login"]), None)
        if not record:
            return 404, {"error": "организация не найдена"}
        mine = set(self.store.organizer_venues(record))
        pending = {r["venue_id"] for r in self.store.venue_requests()
                   if r.get("login") == record["login"] and r.get("status") == "pending"}
        items = [{"id": v["id"], "name": v.get("short_name") or v["name"], "address": v.get("address", "")}
                 for v in self.store.venues() if v["id"] not in mine and v["id"] not in pending]
        return 200, {"venues": sorted(items, key=lambda v: v["name"])}

    def org_venue_remove(self, user: dict, body: dict) -> tuple[int, dict]:
        record = next((o for o in self.store.organizers() if o["login"] == user["login"]), None)
        if not record:
            return 404, {"error": "организация не найдена"}
        venue_id = (body.get("venue_id") or "").strip()
        mine = self.store.organizer_venues(record)
        if venue_id not in mine:
            return 404, {"error": "эта площадка не привязана"}
        if len(mine) <= 1:
            return 400, {"error": "нельзя убрать последнюю площадку — сначала добавьте другую"}

        left = [v for v in mine if v != venue_id]
        organizers = self.store.organizers()
        for item in organizers:
            if item["id"] == record["id"]:
                item["venue_ids"] = left
                item["venue_id"] = left[0] if item.get("venue_id") == venue_id else item.get("venue_id", left[0])
                item["updated_at"] = now_iso()
        self.store.save_organizers(organizers)
        self.store.log("org_venue_remove", {"venue_id": venue_id}, user)
        return 200, {"ok": True, "venues": left}

    def org_venue_request(self, user: dict, body: dict) -> tuple[int, dict]:
        record = next((o for o in self.store.organizers() if o["login"] == user["login"]), None)
        if not record:
            return 404, {"error": "организация не найдена"}
        venue_id = (body.get("venue_id") or "").strip()
        if not any(v["id"] == venue_id for v in self.store.venues()):
            return 400, {"error": "выберите площадку"}
        if venue_id in self.store.organizer_venues(record):
            return 409, {"error": "площадка уже привязана к аккаунту"}

        requests = self.store.venue_requests()
        if any(r["venue_id"] == venue_id and r.get("login") == user["login"] and r.get("status") == "pending" for r in requests):
            return 409, {"error": "заявка на эту площадку уже отправлена"}

        requests.append({
            "id": "vr-" + secrets.token_hex(4),
            "login": user["login"],
            "venue_id": venue_id,
            "status": "pending",
            "created_at": now_iso(),
        })
        self.store.save_venue_requests(requests)
        self.store.log("venue_request", {"venue_id": venue_id}, user)
        return 200, {"ok": True, "message": "Заявка отправлена администратору"}

    def venue_request_action(self, user: dict, body: dict) -> tuple[int, dict]:
        if not self.is_admin(user):
            return 401, {"error": "нужен вход в админку"}
        request_id = body.get("id", "")
        action = body.get("action", "")
        requests = self.store.venue_requests()
        item = next((r for r in requests if r["id"] == request_id), None)
        if not item:
            return 404, {"error": "заявка не найдена"}

        if action == "approve":
            organizers = self.store.organizers()
            record = next((o for o in organizers if o["login"] == item["login"]), None)
            if record:
                venues = self.store.organizer_venues(record)
                if item["venue_id"] not in venues:
                    venues.append(item["venue_id"])
                record["venue_ids"] = venues
                record["venue_id"] = venues[0]
                record["updated_at"] = now_iso()
                self.store.save_organizers(organizers)
            item["status"] = "approved"
        elif action == "reject":
            item["status"] = "rejected"
        else:
            return 400, {"error": "неизвестное действие"}

        requests = [r for r in requests if r["id"] != request_id]
        self.store.save_venue_requests(requests)
        self.store.log("venue_request_" + action, {"id": request_id}, user)
        return 200, {"ok": True, "status": item["status"]}

    def org_submit(self, user: dict, body: dict) -> tuple[int, dict]:
        record = next((o for o in self.store.organizers() if o["login"] == user["login"]), None)
        if not record:
            return 404, {"error": "организация не найдена"}
        if record.get("status") != "active":
            return 403, {"error": "доступ ещё не подтверждён администратором"}
        if not user.get("venue_id"):
            return 400, {"error": "площадка не привязана"}

        fields = body.get("fields") or body
        mine = self.store.organizer_venues(record)
        venue_id = (body.get("venue_id") or fields.get("venue_id") or "").strip()
        if venue_id and venue_id not in mine:
            return 403, {"error": "эта площадка не привязана к аккаунту"}
        if not venue_id:
            venue_id = mine[0] if mine else ""
        if not venue_id:
            return 400, {"error": "площадка не привязана"}

        title = (fields.get("title") or "").strip()
        date_start = (fields.get("date_start") or "").strip()
        if len(title) < 3:
            return 400, {"error": "нужно название"}
        if not date_start:
            return 400, {"error": "нужна дата и время"}

        def number(value):
            try:
                return None if value in (None, "") else int(float(value))
            except (TypeError, ValueError):
                return None

        date_end = (fields.get("date_end") or "").strip() or None
        hour, minute = "12:00", None
        if "T" in date_start:
            time_part = date_start.split("T", 1)[1][:5]
            if re.fullmatch(r"\d{2}:\d{2}", time_part):
                hour = time_part
        iso_start = date_start if date_start.endswith("+05:00") or date_start.endswith("Z") else f"{date_start}:00+05:00"

        genres = [str(g).strip() for g in (fields.get("genres") or []) if str(g).strip()][:6]
        exhibition = bool(fields.get("is_exhibition")) or bool(date_end)
        if exhibition and not date_end:
            return 400, {"error": "для выставки укажите дату окончания"}

        price = number(fields.get("price"))
        tags = []
        if fields.get("is_pushkin") and not fields.get("is_free"):
            tags.append("Пушкинская карта")
        if exhibition:
            tags.append("Выставка")

        event = {
            "id": "ev-org-" + secrets.token_hex(4),
            "title": title[:200],
            "genre": genres[0] if genres else None,
            "genres": genres,
            "event_type": (fields.get("event_type") or "").strip() or None,
            "date_start": iso_start,
            "date_end": date_end,
            "time_note": "в часы работы" if (exhibition or fields.get("workhours")) else None,
            "venue_id": venue_id,
            "hall": (fields.get("hall") or "").strip() or None,
            "price_min": price,
            "price_max": price,
            "is_free": bool(fields.get("is_free")) and price is None,
            "age_limit": (fields.get("age_limit") or "").strip() or None,
            "description": (fields.get("description") or "").strip() or None,
            "image_url": (fields.get("image_url") or "").strip() or None,
            "ticket_url": (fields.get("ticket_url") or "").strip() or None,
            "ticket_partner": None,
            "source": "organizer",
            "source_url": None,
            "tags": tags,
            "status": "draft",
            "review_reason": None,
            "submitted_by": record["login"],
            "created_at": now_iso(),
        }
        self.store.add_draft(event, user)
        return 200, {"ok": True, "event": event}

    def _own_draft(self, user: dict, draft_id: str) -> tuple[dict | None, str]:
        drafts = self.store.drafts()
        item = next((d for d in drafts if d["id"] == draft_id), None)
        if not item:
            return None, "заявка не найдена"
        if item.get("submitted_by") != user["login"]:
            return None, "это чужая заявка"
        if item.get("status") != "draft":
            return None, "заявка уже не черновик"
        return item, ""

    def org_upload(self, user: dict, body: dict) -> tuple[int, dict]:
        if not user or user.get("role") != "organizer":
            return 401, {"error": "нужен вход в кабинет площадки"}
        raw = body.get("__raw__") or b""
        if not raw:
            return 400, {"error": "файл не получен"}
        if len(raw) > 5_000_000:
            return 413, {"error": "файл больше 5 МБ"}

        if raw.startswith(b"\xff\xd8\xff"):
            ext, kind = ".jpg", "image/jpeg"
        elif raw.startswith(b"\x89PNG\r\n\x1a\n"):
            ext, kind = ".png", "image/png"
        elif raw[:4] == b"RIFF" and raw[8:12] == b"WEBP":
            ext, kind = ".webp", "image/webp"
        else:
            return 400, {"error": "поддерживаются JPG, PNG и WEBP"}

        folder = self.store.upload_dir / "org"
        folder.mkdir(parents=True, exist_ok=True)
        name = secrets.token_hex(8) + ext
        path = folder / name
        path.write_bytes(raw)
        os.chmod(path, 0o644)

        url = f"{self.store.public_url}/uploads/org/{name}"
        self.store.log("org_upload", {"name": name, "size": len(raw)}, user)
        return 200, {"ok": True, "url": url, "size": len(raw)}

    def _own_event(self, user: dict, event_id: str) -> tuple[dict | None, str, str]:
        """Своя заявка или опубликованное событие своей площадки."""
        record = next((o for o in self.store.organizers() if o["login"] == user["login"]), None)
        mine_venues = set(self.store.organizer_venues(record)) if record else set()

        drafts = self.store.drafts()
        item = next((d for d in drafts if d["id"] == event_id), None)
        if item and item.get("submitted_by") == user["login"]:
            return item, "draft", ""
        published = self.store.published()
        item = next((e for e in published if e["id"] == event_id), None)
        if item and item.get("venue_id") in mine_venues:
            return item, "published", ""

        trashed = next((t for t in self.store.trash_items()
                        if (t.get("event") or {}).get("id") == event_id), None)
        if trashed:
            item = trashed.get("event") or {}
            if item.get("submitted_by") == user["login"] or item.get("venue_id") in mine_venues:
                item = dict(item)
                item["reject_reason"] = trashed.get("reason") or ""
                return item, "trash", ""
        return None, "", "событие не найдено или принадлежит другой площадке"

    def org_event_save(self, user: dict, body: dict) -> tuple[int, dict]:
        event_id = body.get("id", "")
        item, where, error = self._own_event(user, event_id)
        if not item:
            return 404, {"error": error}

        record = next((o for o in self.store.organizers() if o["login"] == user["login"]), None)
        mine = self.store.organizer_venues(record) if record else []
        venue_id = (body.get("venue_id") or item.get("venue_id") or "").strip()
        if venue_id and venue_id not in mine:
            return 403, {"error": "площадка не привязана"}

        fields = body.get("fields") or {}
        title = (fields.get("title") or item.get("title") or "").strip()
        date_start = (fields.get("date_start") or item.get("date_start") or "").strip()
        if len(title) < 3 or not date_start:
            return 400, {"error": "нужны название и дата"}

        def number(value):
            try:
                return None if value in (None, "") else int(float(value))
            except (TypeError, ValueError):
                return None

        genres = [str(g).strip() for g in (fields.get("genres") or []) if str(g).strip()][:6]
        date_end = (fields.get("date_end") or "").strip() or None
        exhibition = bool(fields.get("is_exhibition")) or bool(date_end)
        price = number(fields.get("price"))
        tags = []
        if fields.get("is_pushkin") and not fields.get("is_free"):
            tags.append("Пушкинская карта")
        if exhibition:
            tags.append("Выставка")

        iso_start = date_start if date_start.endswith("+05:00") else f"{date_start}:00+05:00"
        item.update({
            "title": title[:200],
            "genre": genres[0] if genres else None,
            "genres": genres,
            "event_type": (fields.get("event_type") or "").strip() or None,
            "date_start": iso_start,
            "date_end": date_end,
            "time_note": "в часы работы" if (exhibition or fields.get("workhours")) else None,
            "venue_id": venue_id or item.get("venue_id"),
            "hall": (fields.get("hall") or "").strip() or None,
            "price_min": price,
            "price_max": price,
            "is_free": bool(fields.get("is_free")) and price is None,
            "age_limit": (fields.get("age_limit") or "").strip() or None,
            "description": (fields.get("description") or "").strip() or None,
            "image_url": (fields.get("image_url") or "").strip() or None,
            "ticket_url": (fields.get("ticket_url") or "").strip() or None,
            "tags": tags,
            "status": "draft",
            "submitted_by": user["login"] if where == "published" else item.get("submitted_by"),
            "review_reason": "изменено площадкой" if where == "published" else item.get("review_reason"),
            "updated_at": now_iso(),
        })

        if where in ("published", "trash"):
            if where == "published":
                published = [e for e in self.store.published() if e["id"] != event_id]
                write_json(self.store.events_path, {"generated_at": now_iso(), "city": "Курган",
                                                     "count": len(published), "events": published})
            else:
                kept = [t for t in self.store.trash_items()
                        if (t.get("event") or {}).get("id") != event_id]
                self.store.save_trash(kept)
            item.pop("reject_reason", None)
            item["status"] = "draft"
            item["review_reason"] = None
            item["submitted_by"] = user["login"]
            rejected_ids = self.store.rejected()
            if event_id in rejected_ids:
                rejected_ids.discard(event_id)
                write_json(self.store.rejected_path, {"ids": sorted(rejected_ids)})
            drafts = [d for d in self.store.drafts() if d["id"] != event_id] + [item]
            write_json(self.store.drafts_path, {"generated_at": now_iso(), "count": len(drafts), "events": drafts})
        else:
            drafts = [d for d in self.store.drafts() if d["id"] != event_id] + [item]
            write_json(self.store.drafts_path, {"generated_at": now_iso(), "count": len(drafts), "events": drafts})

        self.store.log("org_event_save", {"id": event_id, "from": where}, user)
        return 200, {"ok": True, "event": item, "to_moderation": where == "published"}

    def org_event_delete(self, user: dict, body: dict) -> tuple[int, dict]:
        event_id = body.get("id", "")
        item, where, error = self._own_event(user, event_id)
        if not item:
            return 404, {"error": error}

        if where == "published":
            published = [e for e in self.store.published() if e["id"] != event_id]
            write_json(self.store.events_path, {"generated_at": now_iso(), "city": "Курган",
                                                 "count": len(published), "events": published})
        if where == "trash":
            kept = [t for t in self.store.trash_items()
                    if (t.get("event") or {}).get("id") != event_id]
            self.store.save_trash(kept)
        drafts = [d for d in self.store.drafts() if d["id"] != event_id]
        write_json(self.store.drafts_path, {"generated_at": now_iso(), "count": len(drafts), "events": drafts})
        self.store.log("org_event_delete", {"id": event_id, "from": where}, user)
        return 200, {"ok": True}

    def org_draft_save(self, user: dict, body: dict) -> tuple[int, dict]:
        draft_id = body.get("id", "")
        item, error = self._own_draft(user, draft_id)
        if not item:
            return 404, {"error": error}

        fields = body.get("fields") or {}
        record = next((o for o in self.store.organizers() if o["login"] == user["login"]), None)
        mine = self.store.organizer_venues(record) if record else []
        venue_id = (body.get("venue_id") or item.get("venue_id") or "").strip()
        if venue_id and venue_id not in mine:
            return 403, {"error": "площадка не привязана"}

        title = (fields.get("title") or item.get("title") or "").strip()
        date_start = (fields.get("date_start") or item.get("date_start") or "").strip()
        if len(title) < 3 or not date_start:
            return 400, {"error": "нужны название и дата"}

        def number(value):
            try:
                return None if value in (None, "") else int(float(value))
            except (TypeError, ValueError):
                return None

        genres = [str(g).strip() for g in (fields.get("genres") or item.get("genres") or []) if str(g).strip()][:6]
        date_end = (fields.get("date_end") or "").strip() or None
        exhibition = bool(fields.get("is_exhibition")) or bool(date_end)
        price = number(fields.get("price"))
        tags = []
        if fields.get("is_pushkin") and not fields.get("is_free"):
            tags.append("Пушкинская карта")
        if exhibition:
            tags.append("Выставка")

        iso_start = date_start if date_start.endswith("+05:00") or date_start.endswith("Z") else f"{date_start}:00+05:00"
        item.update({
            "title": title[:200],
            "genre": genres[0] if genres else None,
            "genres": genres,
            "event_type": (fields.get("event_type") or "").strip() or None,
            "date_start": iso_start,
            "date_end": date_end,
            "time_note": "в часы работы" if (exhibition or fields.get("workhours")) else None,
            "venue_id": venue_id or item.get("venue_id"),
            "hall": (fields.get("hall") or "").strip() or None,
            "price_min": price,
            "price_max": price,
            "is_free": bool(fields.get("is_free")) and price is None,
            "age_limit": (fields.get("age_limit") or "").strip() or None,
            "description": (fields.get("description") or "").strip() or None,
            "image_url": (fields.get("image_url") or "").strip() or None,
            "ticket_url": (fields.get("ticket_url") or "").strip() or None,
            "tags": tags,
            "updated_at": now_iso(),
        })

        drafts = self.store.drafts()
        drafts = [d for d in drafts if d["id"] != draft_id] + [item]
        write_json(self.store.drafts_path, {"generated_at": now_iso(), "count": len(drafts), "events": drafts})
        self.store.log("org_draft_save", {"id": draft_id}, user)
        return 200, {"ok": True, "event": item}

    def org_draft_delete(self, user: dict, body: dict) -> tuple[int, dict]:
        draft_id = body.get("id", "")
        item, error = self._own_draft(user, draft_id)
        if not item:
            return 404, {"error": error}
        drafts = [d for d in self.store.drafts() if d["id"] != draft_id]
        write_json(self.store.drafts_path, {"generated_at": now_iso(), "count": len(drafts), "events": drafts})
        self.store.log("org_draft_delete", {"id": draft_id}, user)
        return 200, {"ok": True}

    def org_metrics(self, user: dict, venue_id: str = "") -> tuple[int, dict]:
        record = next((o for o in self.store.organizers() if o["login"] == user["login"]), None)
        if not record:
            return 404, {"error": "организация не найдена"}
        mine = self.store.organizer_venues(record)
        current = venue_id if venue_id in mine else (mine[0] if mine else "")

        stats = self.store.stats()
        if not stats.get("configured"):
            return 200, {"configured": False, "views": 0, "clicks": 0, "events": []}

        titles = {e["id"]: e.get("title", "") for e in self.store.published() if e.get("venue_id") == current}
        rows = []
        for item in stats.get("events") or []:
            event_id = item.get("id")
            if event_id not in titles:
                continue
            rows.append({"id": event_id, "title": titles[event_id],
                         "views": int(item.get("views") or 0), "clicks": int(item.get("clicks") or 0)})
        rows.sort(key=lambda r: r["views"], reverse=True)
        return 200, {
            "configured": True,
            "views": sum(r["views"] for r in rows),
            "clicks": sum(r["clicks"] for r in rows),
            "events": rows[:20],
        }

    def org_notifications_read(self, user: dict, body: dict) -> tuple[int, dict]:
        changed = self.store.mark_notifications_read(user["login"], (body.get("id") or "").strip())
        return 200, {"ok": True, "read": changed}

    def org_profile(self, user: dict, body: dict) -> tuple[int, dict]:
        record = next((o for o in self.store.organizers() if o["login"] == user["login"]), None)
        if not record:
            return 404, {"error": "организация не найдена"}
        if record.get("status") != "active":
            return 403, {"error": "доступ ещё не подтверждён администратором"}

        mine = self.store.organizer_venues(record)
        requested = (body.get("venue_id") or "").strip()
        venue_id = requested if requested in mine else (mine[0] if mine else "")
        venue = next((v for v in self.store.venues() if v["id"] == venue_id), None)
        if not venue:
            return 404, {"error": "площадка не найдена"}

        fields = body.get("venue") or {}
        name = (fields.get("name") or "").strip()
        address = (fields.get("address") or "").strip()
        if len(name) < 3 or len(address) < 5:
            return 400, {"error": "нужны название и адрес"}

        updated = self.store.upsert_venue({
            "id": venue["id"],
            "name": name,
            "short_name": (fields.get("short_name") or name).strip(),
            "address": address,
            "lat": venue.get("lat"),
            "lng": venue.get("lng"),
            "phone": (fields.get("phone") or "").strip(),
            "site_url": (fields.get("site_url") or "").strip(),
            "hours": (fields.get("hours") or "").strip(),
            "office_hours": (fields.get("office_hours") or "").strip(),
            "description": (fields.get("description") or "").strip(),
            "logo_url": (fields.get("logo_url") or "").strip(),
        })
        if fields.get("description"):
            data = read_json(self.venues_path, {"venues": []})
            for item in data["venues"]:
                if item["id"] == venue["id"]:
                    item["description"] = (fields.get("description") or "").strip()
            write_json(self.venues_path, data)
        self.store.log("org_profile", {"venue_id": venue["id"]}, user)
        return 200, {"ok": True, "venue": updated}

    def org_password(self, user: dict, body: dict) -> tuple[int, dict]:
        record = next((o for o in self.store.organizers() if o["login"] == user["login"]), None)
        if not record:
            return 404, {"error": "организация не найдена"}
        current = body.get("current") or ""
        new = body.get("password") or ""
        if not self.auth.verify(current, record["hash"]):
            return 403, {"error": "текущий пароль неверный"}
        if len(new) < 8:
            return 400, {"error": "новый пароль минимум 8 символов"}

        organizers = self.store.organizers()
        for item in organizers:
            if item["id"] == record["id"]:
                item["hash"] = self.auth.hash_password(new)
                item["updated_at"] = now_iso()
        self.store.save_organizers(organizers)
        self.auth.drop_org_sessions(record["login"])
        self.store.log("org_password", {"login": record["login"]}, user)
        session = self.auth.login_organizer(record)
        return 200, {"ok": True, **session}

    def sources_save(self, body: dict, user: dict) -> tuple[int, dict]:
        action = (body.get("action") or "add").strip()
        scope = "posts" if (body.get("scope") or "").strip() == "posts" else "events"
        items = self.store.sources(scope)

        if action == "delete":
            source_id = str(body.get("id") or "")
            found = next((s for s in items if s.get("id") == source_id), None)
            if not found:
                return 404, {"error": "источник не найден"}
            items = [s for s in items if s.get("id") != source_id]
            self.store.save_sources(items, scope)
            self.store.log("source_delete", {"id": source_id, "url": found.get("url"), "scope": scope}, user)
            return 200, {"ok": True, "items": items}

        name = (body.get("name") or "").strip()
        url = (body.get("url") or "").strip()
        if url and not re.match(r"https?://", url, re.I):
            url = "https://" + url
        kind = (body.get("kind") or "Другое").strip()[:40] or "Другое"
        note = (body.get("note") or "").strip()[:300]
        active = bool(body.get("active", True))
        venue_id = (body.get("venue_id") or "").strip()
        if venue_id and venue_id not in {v.get("id") for v in self.store.venues()}:
            return 400, {"error": "неизвестная площадка"}
        group_id = (body.get("group_id") or "").strip()
        groups = {g.get("id") for g in self.store.source_groups()}
        if group_id and groups and group_id not in groups:
            return 400, {"error": "неизвестная группа правил"}

        if not name:
            return 400, {"error": "укажите название источника"}
        if len(name) > 120:
            return 400, {"error": "название — максимум 120 символов"}
        if not re.fullmatch(r"https?://[^\s]+", url) or len(url) > 500:
            return 400, {"error": "ссылка должна начинаться с http:// или https://"}

        normalized = url.rstrip("/").lower()
        duplicate = next((s for s in items
                          if str(s.get("url", "")).rstrip("/").lower() == normalized
                          and s.get("id") != str(body.get("id") or "")), None)
        if duplicate:
            return 409, {"error": "такая ссылка уже есть: " + duplicate.get("name", "")}

        stamp = now_iso()
        if action == "update":
            source_id = str(body.get("id") or "")
            found = next((s for s in items if s.get("id") == source_id), None)
            if not found:
                return 404, {"error": "источник не найден"}
            found.update({"name": name, "url": url, "kind": kind, "note": note,
                          "active": active, "venue_id": venue_id, "group_id": group_id,
                          "updated_at": stamp})
            result = found
        else:
            result = {
                "id": "src-" + secrets.token_hex(4),
                "name": name,
                "url": url,
                "kind": kind,
                "note": note,
                "active": active,
                "venue_id": venue_id,
                "group_id": group_id,
                "created_at": stamp,
                "updated_at": stamp,
            }
            items.append(result)

        self.store.save_sources(items, scope)
        self.store.log("source_" + ("update" if action == "update" else "add"),
                       {"id": result["id"], "url": url, "scope": scope}, user)
        return 200, {"ok": True, "item": result, "items": items}

    def handle(self, method: str, path: str, body: dict, user: dict | None) -> tuple[int, dict]:
        try:
            if path == "/api/health":
                return 200, {"ok": True, "time": now_iso()}
            if method == "POST" and path == "/api/login":
                session = self.auth.login(body.get("login", ""), body.get("password", ""))
                if not session:
                    return 401, {"error": "неверный логин или пароль"}
                self.store.log("login", {"login": session["login"]}, session)
                return 200, session
            if method == "GET" and path == "/api/org/venues":
                venues = [{"id": v["id"], "name": v.get("short_name") or v["name"], "address": v.get("address", "")}
                          for v in self.store.venues()]
                return 200, {"venues": sorted(venues, key=lambda v: v["name"])}

            if method == "POST" and path == "/api/org/register":
                return self.register_organizer(body)

            if method == "POST" and path == "/api/org/login":
                login = (body.get("login") or "").strip().lower()
                password = body.get("password") or ""
                record = next((o for o in self.store.organizers() if o["login"] == login), None)
                if not record or not self.auth.verify(password, record["hash"]):
                    return 401, {"error": "неверный логин или пароль"}
                if record.get("status") == "blocked":
                    return 403, {"error": "доступ заблокирован — напишите администратору афиши"}
                return 200, self.auth.login_organizer(record)

            if method == "POST" and path == "/api/logout":
                token = body.get("token") or ""
                self.auth.logout(token)
                return 200, {"ok": True}
            if method == "GET" and path == "/api/me":
                return 200, {"user": user, "users_total": len(self.auth.users())}
            if path.startswith("/api/org/") and (not user or user.get("role") != "organizer"):
                return 401, {"error": "сессия истекла — войдите в кабинет заново"}

            if method == "POST" and path == "/api/suggest":
                return self.suggest(body)

            if user is None:
                return 401, {"error": "нужен вход в админку"}

            if method == "POST" and path == "/api/org/state":
                return self.org_state(user, (body.get("venue_id") or "").strip())

            if method == "GET" and path == "/api/org/state":
                return self.org_state(user)

            if method == "GET" and path == "/api/org/venues/available":
                return self.org_available_venues(user)

            if method == "POST" and path == "/api/org/venue/remove":
                return self.org_venue_remove(user, body)

            if method == "POST" and path == "/api/org/venue-request":
                return self.org_venue_request(user, body)

            if method == "POST" and path == "/api/org/submit":
                return self.org_submit(user, body)

            if method == "POST" and path == "/api/org/profile":
                return self.org_profile(user, body)

            if method == "GET" and path == "/api/org/metrics":
                return self.org_metrics(user)

            if method == "POST" and path == "/api/org/metrics":
                return self.org_metrics(user, (body.get("venue_id") or "").strip())

            if method == "POST" and path == "/api/org/notifications/read":
                return self.org_notifications_read(user, body)

            if method == "POST" and path == "/api/org/upload":
                return self.org_upload(user, body)

            if method == "POST" and path == "/api/org/event/save":
                return self.org_event_save(user, body)

            if method == "POST" and path == "/api/org/event/delete":
                return self.org_event_delete(user, body)

            if method == "POST" and path == "/api/org/draft/save":
                return self.org_draft_save(user, body)

            if method == "POST" and path == "/api/org/draft/delete":
                return self.org_draft_delete(user, body)

            if method == "POST" and path == "/api/org/password":
                return self.org_password(user, body)

            if method == "GET" and path == "/api/sources":
                if not self.is_admin(user):
                    return 403, {"error": "источники доступны только администратору"}
                return 200, {"items": self.store.sources("events"),
                             "post_items": self.store.sources("posts")}
            if method == "POST" and path == "/api/sources":
                if not self.is_admin(user):
                    return 403, {"error": "менять источники может только администратор"}
                return self.sources_save(body, user)
            if method == "GET" and path == "/api/source-groups":
                if not self.is_admin(user):
                    return 403, {"error": "правила источников доступны только администратору"}
                return 200, {"groups": self.store.source_groups()}
            if method == "POST" and path == "/api/sources/check":
                if not self.is_admin(user):
                    return 403, {"error": "проверять источники может только администратор"}
                try:
                    request = self.store.queue_source_check(body.get("id") or "all",
                                                            body.get("scope") or "events", user,
                                                            body.get("target") or "")
                except ValueError as exc:
                    return 404, {"error": str(exc)}
                return 200, {"request": request, "items": self.store.sources("events" if (body.get("scope") or "events") != "posts" else "posts")}
            if method == "GET" and path == "/api/sources/check-next":
                if not self.is_admin(user):
                    return 403, {"error": "нужен вход администратора"}
                target = (body.get("target") or "server")
                return 200, {"request": self.store.next_source_check(target)}
            if method == "POST" and path == "/api/sources/check-result":
                if not self.is_admin(user):
                    return 403, {"error": "нужен вход администратора"}
                try:
                    request = self.store.finish_source_check(body.get("request_id", ""),
                                                             body.get("status", "ok"),
                                                             body.get("note", ""), user)
                except ValueError as exc:
                    return 404, {"error": str(exc)}
                return 200, {"ok": True, "request": request}

            if method == "GET" and path == "/api/state":
                return 200, self.store.state()
            if method == "GET" and path == "/api/stats":
                return 200, self.store.stats()
            if method == "POST" and path == "/api/update":
                result = self.store.update(body.get("id", ""), body.get("fields") or {}, user)
                if result.get("status") == "published":
                    self.store.schedule_deploy(user)
                return 200, result
            if method == "POST" and path == "/api/drafts/import":
                if not self.is_admin(user):
                    return 401, {"error": "нужен вход в админку"}
                return self.import_drafts(body, user)
            if method == "POST" and path == "/api/bulk":
                if not self.is_admin(user):
                    return 401, {"error": "нужен вход в админку"}
                ids = [str(i) for i in (body.get("ids") or [])][:200]
                status = body.get("status", "")
                if status not in ("published", "rejected", "draft"):
                    return 400, {"error": "неизвестный статус"}
                done, failed = [], []
                reason = body.get("reason") or ""
                for event_id in ids:
                    try:
                        self.store.set_status(event_id, status, user, reason)
                        done.append(event_id)
                    except Exception:  # noqa: BLE001
                        failed.append(event_id)
                if done:
                    self.store.schedule_deploy(user)
                return 200, {"ok": True, "done": len(done), "failed": len(failed)}

            if method == "POST" and path == "/api/status":
                result = self.store.set_status(body.get("id", ""), body.get("status", ""), user,
                                               body.get("reason") or "")
                self.store.schedule_deploy(user)
                return 200, result
            if method == "POST" and path == "/api/notify":
                result = self.store.notify_message(body.get("venue_id", ""), body.get("text", ""))
                self.store.log("notify_venue", {"venue_id": body.get("venue_id"), "sent": result.get("sent")}, user)
                return 200, result
            if method == "POST" and path == "/api/create":
                result = self.store.create(body.get("fields") or {}, user)
                self.store.schedule_deploy(user)
                return 200, result
            if method == "POST" and path == "/api/restore":
                result = self.store.set_status(body.get("id", ""), "draft", user)
                self.store.schedule_deploy(user)
                return 200, result
            if method == "POST" and path == "/api/purge":
                event_id = body.get("id", "")
                items = [i for i in self.store.trash_items() if (i.get("event") or {}).get("id") != event_id]
                self.store.save_trash(items)
                self.store.log("purge", {"id": event_id}, user)
                return 200, {"ok": True, "trash": len(items)}
            if method == "POST" and path == "/api/empty-trash":
                items = self.store.trash_items()
                self.store.save_trash([])
                self.store.log("trash_empty", {"removed": len(items)}, user)
                return 200, {"ok": True, "removed": len(items)}
            if method == "GET" and path == "/api/organizers":
                if not self.is_admin(user):
                    return 401, {"error": "нужен вход в админку"}
                venues = {v["id"]: (v.get("short_name") or v["name"]) for v in self.store.venues()}
                items = [{
                    "id": o["id"], "login": o["login"], "org_name": o.get("org_name"),
                    "contact": o.get("contact"), "venue_id": o["venue_id"],
                    "venue": venues.get(o["venue_id"], o["venue_id"]),
                    "status": o.get("status", "pending"), "created_at": o.get("created_at"),
                } for o in self.store.organizers()]
                items.sort(key=lambda x: (x["status"] != "pending", x["created_at"] or ""))
                return 200, {"organizers": items}

            if method == "GET" and path == "/api/venue-requests":
                if not self.is_admin(user):
                    return 401, {"error": "нужен вход в админку"}
                venues = {v["id"]: (v.get("short_name") or v["name"]) for v in self.store.venues()}
                items = [{
                    "id": r["id"], "login": r["login"], "venue_id": r["venue_id"],
                    "venue": venues.get(r["venue_id"], r["venue_id"]),
                    "status": r.get("status", "pending"), "created_at": r.get("created_at"),
                } for r in self.store.venue_requests() if r.get("status") == "pending"]
                return 200, {"requests": items}

            if method == "POST" and path == "/api/venue-requests/action":
                return self.venue_request_action(user, body)

            if method == "POST" and path == "/api/organizers/action":
                if not self.is_admin(user):
                    return 401, {"error": "нужен вход в админку"}
                org_id = body.get("id", "")
                action = body.get("action", "")
                organizers = self.store.organizers()
                record = next((o for o in organizers if o["id"] == org_id), None)
                if not record:
                    return 404, {"error": "организация не найдена"}
                result = {"id": org_id, "action": action}
                if action in ("approve", "unblock"):
                    record["status"] = "active"
                elif action == "block":
                    record["status"] = "blocked"
                    self.auth.drop_org_sessions(record["login"])
                elif action == "reset":
                    password = body.get("password") or secrets.token_urlsafe(9)
                    record["hash"] = self.auth.hash_password(password)
                    self.auth.drop_org_sessions(record["login"])
                    result["password"] = password
                elif action == "delete":
                    organizers = [o for o in organizers if o["id"] != org_id]
                    self.auth.drop_org_sessions(record["login"])
                else:
                    return 400, {"error": "неизвестное действие"}
                if action != "delete":
                    record["updated_at"] = now_iso()
                self.store.save_organizers(organizers)
                self.store.log("org_" + action, {"id": org_id}, user)
                return 200, result

            if method == "POST" and path == "/api/venues/save":
                if not self.is_admin(user):
                    return 401, {"error": "нужен вход в админку"}
                venue = self.store.upsert_venue(body.get("venue") or {})
                self.store.log("venue_save", {"id": venue["id"]}, user)
                self.store.schedule_deploy(user)
                return 200, {"ok": True, "venue": venue}

            if method == "POST" and path == "/api/deploy":
                return 200, self.store.deploy(user)
            if method == "POST" and path == "/api/export":
                return 200, {"file": self.store.export(user)}
            return 404, {"error": "неизвестный метод API"}
        except KeyError as exc:
            return 404, {"error": str(exc).strip("'\"")}
        except ValueError as exc:
            return 400, {"error": str(exc)}
        except Exception as exc:  # noqa: BLE001
            traceback.print_exc()
            return 500, {"error": f"внутренняя ошибка: {exc}"}


def make_handler(app_dir: Path, api: Api):
    class Handler(SimpleHTTPRequestHandler):
        extensions_map = {
            **SimpleHTTPRequestHandler.extensions_map,
            ".js": "text/javascript; charset=utf-8",
            ".css": "text/css; charset=utf-8",
            ".webmanifest": "application/manifest+json; charset=utf-8",
            ".json": "application/json; charset=utf-8",
        }

        def __init__(self, *args, **kwargs):
            super().__init__(*args, directory=str(app_dir), **kwargs)

        def log_message(self, fmt, *args):
            if args and "/api/" in str(args[0]):
                sys.stderr.write("  %s\n" % (fmt % args))

        def _json(self, code: int, payload: dict) -> None:
            raw = json.dumps(payload, ensure_ascii=False).encode("utf-8")
            self.send_response(code)
            self.send_header("Content-Type", "application/json; charset=utf-8")
            self.send_header("Content-Length", str(len(raw)))
            self.send_header("Cache-Control", "no-store")
            self.end_headers()
            self.wfile.write(raw)

        def _token(self, query: dict) -> str:
            return self.headers.get("X-Admin-Token") or (query.get("token") or [""])[0]

        def _payload(self):
            content_type = (self.headers.get("Content-Type") or "").lower()
            length = int(self.headers.get("Content-Length") or 0)
            if content_type.startswith("image/"):
                if length > 6_000_000:
                    return None
                return {
                    "__raw__": self.rfile.read(length),
                    "content_type": content_type,
                    "filename": self.headers.get("X-File-Name") or "",
                }
            if length > 1_000_000:
                return None
            try:
                return json.loads(self.rfile.read(length) or b"{}")
            except json.JSONDecodeError:
                return None

        @staticmethod
        def _normalize(path: str) -> str:
            for prefix in ("/admin/api/", "/org/api/"):
                if path.startswith(prefix):
                    return "/api/" + path[len(prefix):]
            return path

        def do_GET(self):
            parsed = urlparse(self.path)
            parsed = parsed._replace(path=self._normalize(parsed.path))
            if parsed.path.startswith("/api/"):
                query = parse_qs(parsed.query)
                user = api.authenticate(self._token(query))
                params = {key: values[0] for key, values in query.items() if values}
                code, payload = api.handle("GET", parsed.path, params, user)
                return self._json(code, payload)
            if parsed.path == "/":
                self.send_response(302)
                self.send_header("Location", "/admin/")
                self.end_headers()
                return
            return super().do_GET()

        def do_POST(self):
            parsed = urlparse(self.path)
            parsed = parsed._replace(path=self._normalize(parsed.path))
            if not parsed.path.startswith("/api/"):
                return self._json(404, {"error": "нет такого пути"})
            body = self._payload()
            if body is None:
                return self._json(400, {"error": "тело запроса должно быть JSON"})
            user = api.authenticate(self._token(parse_qs(parsed.query)))
            code, payload = api.handle("POST", parsed.path, body, user)
            return self._json(code, payload)

    return Handler


# ── CLI ───────────────────────────────────────────────────

def cli_users(auth: Auth, args) -> int:
    try:
        if args.add_user:
            password = args.password or getpass.getpass(f"Пароль для {args.add_user}: ")
            record = auth.add(args.add_user, password, args.name)
            print(f"Добавлен пользователь {record['login']} ({record['name']}), роль {record['role']}")
            print(f"Файл: {auth.path}")
        if args.set_password:
            password = args.password or getpass.getpass(f"Новый пароль для {args.set_password}: ")
            auth.set_password(args.set_password.lower(), password)
            print(f"Пароль обновлён: {args.set_password}")
        if args.remove_user:
            auth.remove(args.remove_user.lower())
            print(f"Пользователь удалён: {args.remove_user}")
        if args.list_users:
            users = auth.users()
            if not users:
                print("Пользователей нет — создайте: --add-user <логин>")
            for u in users:
                print(f"  {u['login']:<16} {u.get('name', ''):<24} {u.get('role', 'admin'):<8} создан {u.get('created_at', '')[:10]}")
        return 0
    except (ValueError, KeyError) as exc:
        print(f"Ошибка: {exc}")
        return 2


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--port", type=int, default=8790)
    ap.add_argument("--bind", default="127.0.0.1")
    ap.add_argument("--data-dir", default=str(PROJECT / "app" / "data"))
    ap.add_argument("--out-dir", default=str(ROOT / "out"))
    ap.add_argument("--token", default=None, help="сервисный токен для скриптов и тестов")
    ap.add_argument("--add-user")
    ap.add_argument("--remove-user")
    ap.add_argument("--set-password")
    ap.add_argument("--list-users", action="store_true")
    ap.add_argument("--name", help="имя пользователя для --add-user")
    ap.add_argument("--password", help="пароль без интерактивного ввода (для скриптов)")
    args = ap.parse_args()

    data_dir = Path(args.data_dir).resolve()
    out_dir = Path(args.out_dir).resolve()
    out_dir.mkdir(parents=True, exist_ok=True)
    auth = Auth(out_dir / "admins.json")

    if any((args.add_user, args.remove_user, args.set_password, args.list_users)):
        return cli_users(auth, args)

    if not (data_dir / "events.json").exists():
        print(f"Нет файла {data_dir / 'events.json'} — укажите --data-dir")
        return 2

    token = args.token or os.environ.get("AFISHA_ADMIN_TOKEN")

    if not auth.users() and not token:
        password = secrets.token_urlsafe(9)
        record = auth.add("admin", password, "Администратор", "owner")
        print("Пользователей не было — создан первый администратор:")
        print(f"  логин:  {record['login']}")
        print(f"  пароль: {password}")
        print("  (смените его: python tools/admin_server.py --set-password admin)\n")

    api = Api(Store(data_dir, out_dir), auth, token)
    host = "127.0.0.1" if args.bind in ("127.0.0.1", "localhost") else args.bind
    httpd = ThreadingHTTPServer((host, args.port), make_handler(PROJECT / "app", api))
    shown = "127.0.0.1" if host == "0.0.0.0" else host
    print(f"Админка:   http://{shown}:{args.port}/admin/")
    print(f"Данные:    {data_dir}")
    print(f"Черновики: {out_dir}")
    print(f"Пользователей: {len(auth.users())}" + (" + сервисный токен" if token else ""))
    if host == "0.0.0.0":
        print("ВНИМАНИЕ: сервер слушает всю сеть. Это демо-режим; вход по логину и паролю.")
    print("Ctrl+C — остановить")
    try:
        httpd.serve_forever()
    except KeyboardInterrupt:
        print("\nОстановлено")
    return 0


if __name__ == "__main__":
    sys.exit(main())
