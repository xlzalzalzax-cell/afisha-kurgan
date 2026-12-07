#!/usr/bin/env python3
"""Аналитика афиши: просмотры карточек и переходы «Купить».

    python tools/analytics_server.py --port 8799 --data-dir app/data --out-dir tools/out

Эндпоинты (снаружи через nginx):
    POST /api/track   {"id": "...", "kind": "view"|"click"}
    GET  /go/<id>     302 на билетную ссылку + счётчик клика
    GET  /api/stats?token=...   агрегаты (только для своих)

Никаких cookies и персональных данных: считаем только события по id,
с разбивкой по дням. Файл счётчиков — tools/out/analytics.json.
"""

from __future__ import annotations

import argparse
import json
import os
import secrets
import threading
import time
from collections import defaultdict
from datetime import datetime, timezone, timedelta
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import urlparse, parse_qs, quote
import urllib.request

TZ = timezone(timedelta(hours=5))
EVENTS_CACHE: dict[str, dict] = {}
CACHE_MTIME = 0.0
LOCK = threading.Lock()
COUNTERS: dict[str, dict] = {}
COUNTERS_PATH: Path | None = None
RATE: dict[str, list[float]] = defaultdict(list)
TOKEN = ""
ORG_TOKENS: dict[str, str] = {}
VENUE_CHATS: dict[str, str] = {}
TRUSTED_VENUES: set[str] = set()
SUBMISSIONS_PATH: Path | None = None
SYNC_PATH: Path | None = None
GOING_PATH: Path | None = None
PUSH_PATH: Path | None = None
VAPID_PUBLIC = ""
SYNC_TTL_DAYS = 90
DATA_DIR = Path(".")
KINDS = ("view", "click")


def load_submissions() -> list[dict]:
    if SUBMISSIONS_PATH and SUBMISSIONS_PATH.exists():
        try:
            return json.loads(SUBMISSIONS_PATH.read_text(encoding="utf-8")).get("submissions") or []
        except (json.JSONDecodeError, OSError):
            return []
    return []


def save_submissions(items: list[dict]) -> None:
    if not SUBMISSIONS_PATH:
        return
    tmp = SUBMISSIONS_PATH.with_suffix(".tmp")
    tmp.write_text(json.dumps({"submissions": items}, ensure_ascii=False, indent=2), encoding="utf-8")
    tmp.replace(SUBMISSIONS_PATH)


def today() -> str:
    return datetime.now(TZ).strftime("%Y-%m-%d")


def load_events(force: bool = False) -> dict[str, dict]:
    global EVENTS_CACHE, CACHE_MTIME
    path = DATA_DIR / "events.json"
    try:
        mtime = path.stat().st_mtime
    except OSError:
        return EVENTS_CACHE
    if not force and mtime == CACHE_MTIME:
        return EVENTS_CACHE
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
        EVENTS_CACHE = {e["id"]: e for e in data.get("events") or []}
        CACHE_MTIME = mtime
    except (json.JSONDecodeError, OSError, KeyError):
        pass
    return EVENTS_CACHE


def load_counters() -> None:
    global COUNTERS
    if COUNTERS_PATH and COUNTERS_PATH.exists():
        try:
            COUNTERS = json.loads(COUNTERS_PATH.read_text(encoding="utf-8"))
        except (json.JSONDecodeError, OSError):
            COUNTERS = {}


def save_counters() -> None:
    if not COUNTERS_PATH:
        return
    tmp = COUNTERS_PATH.with_suffix(".tmp")
    tmp.write_text(json.dumps(COUNTERS, ensure_ascii=False), encoding="utf-8")
    tmp.replace(COUNTERS_PATH)


def bump(event_id: str, kind: str) -> None:
    if not event_id or kind not in KINDS:
        return
    day = today()
    with LOCK:
        entry = COUNTERS.setdefault(event_id, {"view": 0, "click": 0, "days": {}})
        entry[kind] = int(entry.get(kind, 0)) + 1
        days = entry.setdefault("days", {})
        day_entry = days.setdefault(day, {"view": 0, "click": 0})
        day_entry[kind] = int(day_entry.get(kind, 0)) + 1
        save_counters()


def allowed(ip: str, limit: int = 90) -> bool:
    """Простое ограничение: не больше limit событий в минуту с одного адреса."""
    now = time.time()
    window = RATE[ip]
    RATE[ip] = [t for t in window if now - t < 60]
    if len(RATE[ip]) >= limit:
        return False
    RATE[ip].append(now)
    return True


def load_push() -> list[dict]:
    if PUSH_PATH and PUSH_PATH.exists():
        try:
            return json.loads(PUSH_PATH.read_text(encoding="utf-8")).get("subscriptions") or []
        except (json.JSONDecodeError, OSError):
            return []
    return []


def save_push(items: list[dict]) -> None:
    if not PUSH_PATH:
        return
    tmp = PUSH_PATH.with_suffix(".tmp")
    tmp.write_text(json.dumps({"subscriptions": items}, ensure_ascii=False), encoding="utf-8")
    tmp.replace(PUSH_PATH)


def load_going() -> dict:
    if GOING_PATH and GOING_PATH.exists():
        try:
            return json.loads(GOING_PATH.read_text(encoding="utf-8"))
        except (json.JSONDecodeError, OSError):
            return {}
    return {}


def save_going(data: dict) -> None:
    if not GOING_PATH:
        return
    tmp = GOING_PATH.with_suffix(".tmp")
    tmp.write_text(json.dumps(data, ensure_ascii=False), encoding="utf-8")
    tmp.replace(GOING_PATH)


def load_sync() -> dict:
    if SYNC_PATH and SYNC_PATH.exists():
        try:
            return json.loads(SYNC_PATH.read_text(encoding="utf-8"))
        except (json.JSONDecodeError, OSError):
            return {}
    return {}


def save_sync(data: dict) -> None:
    if not SYNC_PATH:
        return
    tmp = SYNC_PATH.with_suffix(".tmp")
    tmp.write_text(json.dumps(data, ensure_ascii=False), encoding="utf-8")
    tmp.replace(SYNC_PATH)


def new_code() -> str:
    alphabet = "abcdefghjkmnpqrstuvwxyz23456789"
    return "".join(secrets.choice(alphabet) for _ in range(8))


def notify(text: str) -> None:
    """Сообщает админу о новой заявке: Telegram или вебхук, если настроены."""
    token = os.environ.get("NOTIFY_TELEGRAM_TOKEN", "")
    chat = os.environ.get("NOTIFY_TELEGRAM_CHAT", "")
    if token and chat:
        try:
            payload = json.dumps({"chat_id": chat, "text": text, "disable_web_page_preview": True}).encode()
            req = urllib.request.Request(
                f"https://api.telegram.org/bot{token}/sendMessage",
                data=payload, headers={"Content-Type": "application/json"}, method="POST")
            urllib.request.urlopen(req, timeout=6).read()
        except Exception as exc:  # noqa: BLE001
            print("telegram: не отправлено:", type(exc).__name__, flush=True)

    hook = os.environ.get("NOTIFY_WEBHOOK_URL", "")
    if hook:
        try:
            req = urllib.request.Request(hook, data=json.dumps({"text": text}).encode(),
                                         headers={"Content-Type": "application/json"}, method="POST")
            urllib.request.urlopen(req, timeout=6).read()
        except Exception as exc:  # noqa: BLE001
            print("webhook: не отправлено:", type(exc).__name__, flush=True)


def send_to_chat(chat: str, text: str) -> bool:
    """Отправляет сообщение площадке в Telegram, если задан токен бота."""
    token = os.environ.get("NOTIFY_TELEGRAM_TOKEN", "")
    if not (token and chat):
        return False
    try:
        payload = json.dumps({"chat_id": chat, "text": text, "disable_web_page_preview": True}).encode()
        req = urllib.request.Request(
            f"https://api.telegram.org/bot{token}/sendMessage",
            data=payload, headers={"Content-Type": "application/json"}, method="POST")
        urllib.request.urlopen(req, timeout=6).read()
        return True
    except Exception as exc:  # noqa: BLE001
        print("venue telegram: не отправлено:", type(exc).__name__, flush=True)
        return False


class Handler(BaseHTTPRequestHandler):
    server_version = "AfishaAnalytics/1.0"

    def log_message(self, fmt: str, *args) -> None:  # noqa: D401
        print(f"{self.address_string()} {fmt % args}", flush=True)

    def _json(self, code: int, payload: dict) -> None:
        body = json.dumps(payload, ensure_ascii=False).encode("utf-8")
        self.send_response(code)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        self.wfile.write(body)

    def _admin_token(self, parsed) -> str:
        header = self.headers.get("X-Admin-Token") or ""
        if header:
            return header.strip()
        return (parse_qs(parsed.query).get("token") or [""])[0].strip()

    def _push_body(self, limit: int = 32768) -> dict | None:
        try:
            length = min(int(self.headers.get("Content-Length") or 0), limit)
            return json.loads(self.rfile.read(length) or b"{}")
        except (ValueError, json.JSONDecodeError):
            return None

    def _handle_push_subscribe(self) -> None:
        if not allowed(self.client_address[0], limit=20):
            self._json(429, {"error": "too many requests"})
            return
        payload = self._push_body()
        sub = (payload or {}).get("subscription") or {}
        if not (sub.get("endpoint") and (sub.get("keys") or {}).get("p256dh")):
            self._json(400, {"error": "нужна подписка браузера"})
            return
        events = [str(x)[:120] for x in (payload.get("events") or [])][:100]
        favorites = [str(x)[:120] for x in (payload.get("favorites") or [])][:100]
        prefs = (payload or {}).get("prefs") or {}
        record = {"endpoint": str(sub["endpoint"])[:600], "keys": sub.get("keys"), "events": events,
                  "favorites": favorites,
                  "prefs": {"day": prefs.get("day", True) is not False, "soon": prefs.get("soon", True) is not False},
                  "updated_at": datetime.now(TZ).isoformat(timespec="seconds")}
        with LOCK:
            items = load_push()
            items = [i for i in items if i.get("endpoint") != record["endpoint"]]
            items.append(record)
            save_push(items)
        self._json(200, {"ok": True, "count": len(items)})

    def _handle_push_events(self) -> None:
        payload = self._push_body(8192) or {}
        endpoint = str(payload.get("endpoint") or "")[:600]
        events = [str(x)[:120] for x in (payload.get("events") or [])][:100]
        favorites = [str(x)[:120] for x in (payload.get("favorites") or [])][:100]
        prefs = payload.get("prefs")
        if not endpoint:
            self._json(400, {"error": "нет endpoint"})
            return
        with LOCK:
            items = load_push()
            changed = False
            for item in items:
                if item.get("endpoint") == endpoint:
                    item["events"] = events
                    item["favorites"] = favorites
                    if isinstance(prefs, dict):
                        item["prefs"] = {"day": prefs.get("day", True) is not False,
                                         "soon": prefs.get("soon", True) is not False}
                    item["updated_at"] = datetime.now(TZ).isoformat(timespec="seconds")
                    changed = True
            if changed:
                save_push(items)
        self._json(200, {"ok": True, "changed": changed})

    def _handle_going(self) -> None:
        if not allowed(self.client_address[0], limit=120):
            self._json(429, {"error": "too many requests"})
            return
        try:
            length = min(int(self.headers.get("Content-Length") or 0), 2048)
            payload = json.loads(self.rfile.read(length) or b"{}")
        except (ValueError, json.JSONDecodeError):
            self._json(400, {"error": "bad json"})
            return
        event_id = str(payload.get("id") or "")[:120]
        delta = 1 if payload.get("delta", 1) > 0 else -1
        if not event_id:
            self._json(400, {"error": "нет id"})
            return
        with LOCK:
            counts = load_going()
            value = max(0, int(counts.get(event_id, 0)) + delta)
            counts[event_id] = value
            save_going(counts)
        self._json(200, {"id": event_id, "count": value})

    def _handle_sync_save(self) -> None:
        if not allowed(self.client_address[0], limit=30):
            self._json(429, {"error": "too many requests"})
            return
        try:
            length = min(int(self.headers.get("Content-Length") or 0), 65536)
            payload = json.loads(self.rfile.read(length) or b"{}")
        except (ValueError, json.JSONDecodeError):
            self._json(400, {"error": "bad json"})
            return

        profile = payload.get("profile")
        if not isinstance(profile, dict):
            self._json(400, {"error": "profile должен быть объектом"})
            return
        if len(json.dumps(profile, ensure_ascii=False)) > 40000:
            self._json(413, {"error": "профиль слишком большой"})
            return

        code = str(payload.get("code") or "").strip().lower()
        now = datetime.now(TZ)
        with LOCK:
            data = load_sync()
            if not code or code not in data:
                code = new_code()
                while code in data:
                    code = new_code()
            data[code] = {
                "profile": profile,
                "updated_at": now.isoformat(timespec="seconds"),
                "updated_ts": time.time(),
            }
            save_sync(data)
        self._json(200, {"code": code, "updated_at": now.isoformat(timespec="seconds")})

    def _handle_notify_venue(self) -> None:
        token = self.headers.get("X-Admin-Token") or (parse_qs(urlparse(self.path).query).get("token") or [""])[0]
        if not TOKEN or token != TOKEN:
            self._json(401, {"error": "unauthorized"})
            return
        try:
            length = min(int(self.headers.get("Content-Length") or 0), 4096)
            payload = json.loads(self.rfile.read(length) or b"{}")
        except (ValueError, json.JSONDecodeError):
            self._json(400, {"error": "bad json"})
            return
        venue_id = str(payload.get("venue_id") or "")
        text = str(payload.get("text") or "")[:1500]
        chat = VENUE_CHATS.get(venue_id)
        if not chat:
            self._json(200, {"sent": False, "reason": "для площадки не указан чат"})
            return
        self._json(200, {"sent": send_to_chat(chat, text)})

    def _handle_submit(self) -> None:
        token = self.headers.get("X-Org-Token") or (parse_qs(urlparse(self.path).query).get("token") or [""])[0]
        venue_id = ORG_TOKENS.get(token)
        if not venue_id:
            self._json(401, {"error": "unauthorized"})
            return

        try:
            length = min(int(self.headers.get("Content-Length") or 0), 16384)
            payload = json.loads(self.rfile.read(length) or b"{}")
        except (ValueError, json.JSONDecodeError):
            self._json(400, {"error": "bad json"})
            return

        title = str(payload.get("title") or "").strip()[:200]
        date_start = str(payload.get("date_start") or "").strip()[:40]
        if not title or not date_start:
            self._json(400, {"error": "нужны название и дата"})
            return
        try:
            datetime.fromisoformat(date_start.replace(" ", "T"))
        except ValueError:
            self._json(400, {"error": "дата в формате 2026-12-20T18:00"})
            return

        def num(key):
            value = payload.get(key)
            try:
                return int(value) if value not in (None, "") else None
            except (TypeError, ValueError):
                return None

        record = {
            "id": f"ev-org-{os.urandom(4).hex()}",
            "venue_id": venue_id,
            "title": title,
            "date_start": date_start,
            "hall": (str(payload.get("hall") or "").strip() or None),
            "price_min": num("price_min"),
            "price_max": num("price_max"),
            "is_free": bool(payload.get("is_free")),
            "age_limit": (str(payload.get("age_limit") or "").strip() or None),
            "description": (str(payload.get("description") or "").strip()[:4000] or None),
            "ticket_url": (str(payload.get("ticket_url") or "").strip() or None),
            "image_url": (str(payload.get("image_url") or "").strip() or None),
            "source": "organizer",
            "status": "approved" if venue_id in TRUSTED_VENUES else "draft",
            "submitted_at": datetime.now(TZ).isoformat(timespec="seconds"),
        }

        with LOCK:
            items = load_submissions()
            items.append(record)
            save_submissions(items)
        notify(f"Новая заявка: {title} · {date_start[:16]} · площадка {venue_id}")
        self._json(200, {"ok": True, "id": record["id"]})

    def do_POST(self) -> None:  # noqa: N802
        path = urlparse(self.path).path

        if path == "/api/push/subscribe":
            self._handle_push_subscribe()
            return

        if path == "/api/push/unsubscribe":
            payload = self._push_body(2048) or {}
            endpoint = str(payload.get("endpoint") or "")[:600]
            if not endpoint:
                self._json(400, {"error": "нет endpoint"})
                return
            with LOCK:
                items = load_push()
                left = [i for i in items if i.get("endpoint") != endpoint]
                save_push(left)
            self._json(200, {"ok": True})
            return

        if path == "/api/push/remove":
            payload = self._push_body(4096) or {}
            token = payload.get("token") or ""
            if not TOKEN or token != TOKEN:
                self._json(401, {"error": "unauthorized"})
                return
            endpoint = str(payload.get("endpoint") or "")
            with LOCK:
                items = load_push()
                left = [i for i in items if i.get("endpoint") != endpoint]
                save_push(left)
            self._json(200, {"ok": True, "left": len(left)})
            return

        if path == "/api/push/events":
            self._handle_push_events()
            return

        if path == "/api/going":
            self._handle_going()
            return

        if path == "/api/sync/save":
            self._handle_sync_save()
            return

        if path == "/api/notify-venue":
            self._handle_notify_venue()
            return

        if path == "/api/submit":
            self._handle_submit()
            return

        if path != "/api/track":
            self._json(404, {"error": "not found"})
            return
        if not allowed(self.client_address[0]):
            self._json(429, {"error": "too many requests"})
            return
        try:
            length = min(int(self.headers.get("Content-Length") or 0), 4096)
            payload = json.loads(self.rfile.read(length) or b"{}")
        except (ValueError, json.JSONDecodeError):
            self._json(400, {"error": "bad json"})
            return

        event_id = str(payload.get("id") or "")[:120]
        kind = str(payload.get("kind") or "")
        if not event_id or kind not in KINDS:
            self._json(400, {"error": "bad payload"})
            return
        bump(event_id, kind)
        self._json(200, {"ok": True})

    def do_GET(self) -> None:  # noqa: N802
        parsed = urlparse(self.path)
        path = parsed.path

        if path == "/api/push/subscriptions":
            token = self._admin_token(parsed)
            if not TOKEN or token != TOKEN:
                self._json(401, {"error": "unauthorized"})
                return
            self._json(200, {"subscriptions": load_push()})
            return

        if path == "/api/push/key":
            self._json(200, {"key": VAPID_PUBLIC})
            return


        if path == "/api/org/state":
            token = (parse_qs(parsed.query).get("token") or [""])[0]
            venue_id = ORG_TOKENS.get(token)
            if not venue_id:
                self._json(401, {"error": "unauthorized"})
                return
            events = load_events()
            rows = []
            for event_id, entry in COUNTERS.items():
                meta = events.get(event_id)
                if not meta or meta.get("venue_id") != venue_id:
                    continue
                rows.append({
                    "id": event_id,
                    "title": meta.get("title"),
                    "date_start": meta.get("date_start"),
                    "views": entry.get("view", 0),
                    "clicks": entry.get("click", 0),
                })
            rows.sort(key=lambda r: (-r["clicks"], -r["views"]))
            mine = [e for e in events.values() if e.get("venue_id") == venue_id]
            mine.sort(key=lambda e: e.get("date_start") or "")
            submissions = [s for s in load_submissions() if s.get("venue_id") == venue_id]
            self._json(200, {
                "venue_id": venue_id,
                "published": [{"id": e["id"], "title": e.get("title"), "date_start": e.get("date_start")} for e in mine],
                "stats": rows,
                "submissions": submissions,
            })
            return

        if path == "/api/sync/save":
            self._handle_sync_save()
            return

        if path == "/api/notify-venue":
            self._handle_notify_venue()
            return

        if path == "/api/going":
            self._json(200, {"counts": load_going()})
            return

        if path == "/api/sync/load":
            code = (parse_qs(parsed.query).get("code") or [""])[0].strip().lower()
            data = load_sync()
            entry = data.get(code)
            if not entry:
                self._json(404, {"error": "код не найден"})
                return
            age = time.time() - entry.get("updated_ts", 0)
            if age > SYNC_TTL_DAYS * 86400:
                self._json(410, {"error": "срок хранения кода истёк"})
                return
            self._json(200, {"profile": entry.get("profile"), "updated_at": entry.get("updated_at")})
            return

        if path == "/api/submissions":
            token = self._admin_token(parsed)
            if not TOKEN or token != TOKEN:
                self._json(401, {"error": "unauthorized"})
                return
            self._json(200, {"submissions": load_submissions()})
            return

        if path.startswith("/go/"):
            event_id = path[4:]
            events = load_events()
            event = events.get(event_id)
            if not event:
                self._json(404, {"error": "unknown event"})
                return
            target = event.get("ticket_url") or event.get("source_url") or "/"
            bump(event_id, "click")
            self.send_response(302)
            self.send_header("Location", target)
            self.send_header("Cache-Control", "no-store")
            self.end_headers()
            return

        if path == "/api/stats":
            token = self._admin_token(parsed)
            if not TOKEN or token != TOKEN:
                self._json(401, {"error": "unauthorized"})
                return
            events = load_events()
            rows = []
            for event_id, entry in COUNTERS.items():
                meta = events.get(event_id) or {}
                rows.append({
                    "id": event_id,
                    "title": meta.get("title"),
                    "date_start": meta.get("date_start"),
                    "venue_id": meta.get("venue_id"),
                    "views": entry.get("view", 0),
                    "clicks": entry.get("click", 0),
                })
            rows.sort(key=lambda r: (-r["clicks"], -r["views"]))
            total_views = sum(r["views"] for r in rows)
            total_clicks = sum(r["clicks"] for r in rows)
            self._json(200, {"total_views": total_views, "total_clicks": total_clicks,
                             "events": rows, "updated": datetime.now(TZ).isoformat(timespec="seconds")})
            return

        self._json(404, {"error": "not found"})


def main() -> int:
    global COUNTERS_PATH, TOKEN, DATA_DIR, SUBMISSIONS_PATH, ORG_TOKENS, SYNC_PATH, GOING_PATH, PUSH_PATH, VAPID_PUBLIC
    ap = argparse.ArgumentParser()
    ap.add_argument("--port", type=int, default=8799)
    ap.add_argument("--bind", default="127.0.0.1")
    ap.add_argument("--data-dir", default=str(Path(__file__).resolve().parent.parent / "app" / "data"))
    ap.add_argument("--out-dir", default=str(Path(__file__).resolve().parent / "out"))
    args = ap.parse_args()

    DATA_DIR = Path(args.data_dir)
    out_dir = Path(args.out_dir)
    out_dir.mkdir(parents=True, exist_ok=True)
    COUNTERS_PATH = out_dir / "analytics.json"
    SUBMISSIONS_PATH = out_dir / "submissions.json"
    SYNC_PATH = out_dir / "sync.json"
    GOING_PATH = out_dir / "going.json"
    PUSH_PATH = out_dir / "push.json"
    TOKEN = os.environ.get("ANALYTICS_TOKEN", "")

    # ANALYTICS_ORG_TOKENS="ven-filarmonia:token1,ven-drama:token2"
    for pair in (os.environ.get("ANALYTICS_ORG_TOKENS") or "").split(","):
        if ":" in pair:
            venue_id, token = pair.split(":", 1)
            ORG_TOKENS[token.strip()] = venue_id.strip()

    global VENUE_CHATS
    for venue_id in (os.environ.get("TRUSTED_VENUES") or "").split(","):
        if venue_id.strip():
            TRUSTED_VENUES.add(venue_id.strip())

    for pair in (os.environ.get("VENUE_CHATS") or "").split(","):
        if ":" in pair:
            venue_id, chat = pair.split(":", 1)
            VENUE_CHATS[venue_id.strip()] = chat.strip()

    vapid_path = out_dir / "vapid.json"
    if vapid_path.exists():
        try:
            VAPID_PUBLIC = json.loads(vapid_path.read_text(encoding="utf-8")).get("public_b64", "")
        except (json.JSONDecodeError, OSError):
            VAPID_PUBLIC = ""

    load_counters()
    load_events(force=True)

    server = ThreadingHTTPServer((args.bind, args.port), Handler)
    print(f"аналитика слушает http://{args.bind}:{args.port} · данные: {COUNTERS_PATH}", flush=True)
    print(f"организаторов: {len(ORG_TOKENS)}", flush=True)
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        save_counters()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
