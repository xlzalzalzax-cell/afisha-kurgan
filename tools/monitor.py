#!/usr/bin/env python3
"""Мониторинг афиши: доступность, данные, API, сертификат.

    python tools/monitor.py              # одна проверка (для планировщика)
    python tools/monitor.py --report     # сводка за сутки
    python tools/monitor.py --self-test  # проверка самой логики на «плохом» адресе

Результат: tools/out/monitor.jsonl (история), tools/out/monitor-state.json (состояние),
уведомления в Telegram или webhook, если они настроены.
"""

from __future__ import annotations

import argparse
import json
import os
import socket
import ssl
import sys
import time
import urllib.error
import urllib.request
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timedelta, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parent
OUT = ROOT / "out"
STATE = OUT / "monitor-state.json"
HISTORY = OUT / "monitor.jsonl"
INCIDENTS = OUT / "incidents.log"

BASE = os.environ.get("AFISHA_URL", "https://85.198.101.95.nip.io").rstrip("/")
TZ = timezone(timedelta(hours=5))
CHECK_TIMEOUT = 8
NOTIFY_REPEAT_MIN = 30
KEEP_CHECKS = 288  # сутки при проверке раз в 5 минут


def now() -> datetime:
    return datetime.now(TZ)


def load_json(path: Path, default):
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return default


def save_json(path: Path, data) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(".tmp")
    tmp.write_text(json.dumps(data, ensure_ascii=False, indent=1), encoding="utf-8")
    tmp.replace(path)


def http_check(url: str) -> dict:
    started = time.perf_counter()
    try:
        req = urllib.request.Request(url, headers={"User-Agent": "afisha-monitor/1.0"})
        with urllib.request.urlopen(req, timeout=CHECK_TIMEOUT) as resp:
            body = resp.read(200000)
            elapsed = round((time.perf_counter() - started) * 1000)
            return {"ok": resp.status == 200, "status": resp.status, "ms": elapsed,
                    "size": len(body), "body": body}
    except urllib.error.HTTPError as exc:
        return {"ok": False, "status": exc.code, "ms": round((time.perf_counter() - started) * 1000),
                "size": 0, "error": f"HTTP {exc.code}"}
    except Exception as exc:  # noqa: BLE001
        return {"ok": False, "status": 0, "ms": round((time.perf_counter() - started) * 1000),
                "size": 0, "error": type(exc).__name__}


def cert_days_left(host: str) -> int | None:
    try:
        context = ssl.create_default_context()
        with socket.create_connection((host, 443), timeout=10) as sock:
            with context.wrap_socket(sock, server_hostname=host) as tls:
                cert = tls.getpeercert()
        expires = datetime.strptime(cert["notAfter"], "%b %d %H:%M:%S %Y %Z").replace(tzinfo=timezone.utc)
        return (expires - datetime.now(timezone.utc)).days
    except Exception:  # noqa: BLE001
        return None


def run_checks() -> list[dict]:
    """Все проверки идут параллельно: при сбое сети не ждём таймауты по очереди."""
    host = BASE.split("//", 1)[-1].split("/")[0]

    def health() -> dict:
        result = http_check(f"{BASE}/health.txt")
        body = result.pop("body", b"") or b""
        text = body.decode("utf-8", "replace")
        result.update({
            "name": "health.txt",
            "detail": text.strip().splitlines()[-1] if text.strip() else "",
            "ok": result["ok"] and "events:" in text,
        })
        return result

    def index() -> dict:
        result = http_check(f"{BASE}/")
        html = result.pop("body", b"") or b""
        result.update({"name": "главная страница", "detail": "",
                       "ok": result["ok"] and "Афиша".encode() in html})
        return result

    def data() -> dict:
        result = http_check(f"{BASE}/data/data.js")
        result.pop("body", None)
        result.update({"name": "данные афиши", "detail": f"{round(result['size'] / 1024)} КБ",
                       "ok": result["ok"] and result["size"] > 50000})
        return result

    def api() -> dict:
        result = http_check(f"{BASE}/api/going")
        body = result.pop("body", b"") or b""
        result.update({"name": "API счётчика", "ok": result["ok"] and b"counts" in body, "detail": ""})
        return result

    def page(path: str, name: str) -> dict:
        result = http_check(f"{BASE}{path}")
        result.pop("body", None)
        result.update({"name": name, "detail": ""})
        return result

    def cert() -> dict:
        days = cert_days_left(host)
        return {"name": "сертификат", "ok": days is None or days > 14,
                "status": 0 if days is None else 200, "ms": 0, "size": 0,
                "detail": "не проверен" if days is None else f"осталось {days} дн."}

    jobs = [
        health,
        index,
        data,
        api,
        lambda: page("/admin/", "админка"),
        lambda: page("/org/", "кабинет площадки"),
        cert,
    ]

    with ThreadPoolExecutor(max_workers=len(jobs)) as pool:
        return list(pool.map(lambda fn: fn(), jobs))


def notify(text: str) -> bool:
    """Telegram, если есть токен, иначе webhook, если задан."""
    token = os.environ.get("AFISHA_TELEGRAM_TOKEN", "").strip()
    chat = os.environ.get("AFISHA_TELEGRAM_CHAT", "").strip()
    token_file = ROOT / "bin" / "telegram.txt"
    if token_file.exists():
        lines = [l.strip() for l in token_file.read_text(encoding="utf-8-sig").splitlines() if l.strip()]
        token = token or (lines[0] if lines else "")
        chat = chat or (lines[1] if len(lines) > 1 else "")

    if token and chat:
        try:
            payload = urllib.parse.urlencode({"chat_id": chat, "text": text, "parse_mode": "HTML"}).encode()
            url = f"https://api.telegram.org/bot{token}/sendMessage"
            with urllib.request.urlopen(urllib.request.Request(url, data=payload), timeout=15) as resp:
                return resp.status == 200
        except Exception:  # noqa: BLE001
            pass

    webhook = os.environ.get("AFISHA_NOTIFY_WEBHOOK", "").strip()
    hook_file = ROOT / "bin" / "webhook.txt"
    if not webhook and hook_file.exists():
        webhook = hook_file.read_text(encoding="utf-8-sig").strip()
    if webhook:
        try:
            payload = json.dumps({"text": text}).encode()
            req = urllib.request.Request(webhook, data=payload, headers={"Content-Type": "application/json"})
            with urllib.request.urlopen(req, timeout=15) as resp:
                return resp.status < 300
        except Exception:  # noqa: BLE001
            return False
    return False


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--report", action="store_true", help="сводка за сутки")
    ap.add_argument("--self-test", action="store_true", help="проверить обработку сбоя")
    ap.add_argument("--url", default=None)
    args = ap.parse_args()

    global BASE
    if args.url:
        BASE = args.url.rstrip("/")

    if args.report:
        return report()

    checks = run_checks()
    failed = [c for c in checks if not c["ok"]]
    stamp = now()

    state = load_json(STATE, {"failing_since": None, "last_notified": None, "checks": []})
    checks_hist = state.get("checks") or []
    checks_hist.append({
        "ts": stamp.isoformat(timespec="seconds"),
        "ok": not failed,
        "failed": [c["name"] for c in failed],
        "ms": max((c["ms"] for c in checks), default=0),
    })
    state["checks"] = checks_hist[-KEEP_CHECKS:]

    OUT.mkdir(parents=True, exist_ok=True)
    with HISTORY.open("a", encoding="utf-8") as fh:
        fh.write(json.dumps({"ts": stamp.isoformat(timespec="seconds"), "ok": not failed,
                             "checks": [{k: v for k, v in c.items() if k != "body"} for c in checks]},
                            ensure_ascii=False) + "\n")

    if failed:
        if not state.get("failing_since"):
            state["failing_since"] = stamp.isoformat(timespec="seconds")
        names = ", ".join(f"{c['name']} ({c.get('error') or c.get('status')})" for c in failed)
        with INCIDENTS.open("a", encoding="utf-8") as fh:
            fh.write(f"{stamp.isoformat(timespec='seconds')} СБОЙ: {names}\n")
        print(f"СБОЙ: {names}")

        last_notified = state.get("last_notified")
        due = True
        if last_notified:
            try:
                due = (stamp - datetime.fromisoformat(last_notified)).total_seconds() > NOTIFY_REPEAT_MIN * 60
            except ValueError:
                due = True
        if due and not args.self_test:
            text = (f"⚠️ <b>Афиша Кургана недоступна</b>\n{names}\n"
                    f"Проверено: {stamp.strftime('%d.%m %H:%M')}\n{BASE}")
            if notify(text):
                state["last_notified"] = stamp.isoformat(timespec="seconds")
                print("уведомление отправлено")
            else:
                print("уведомление не отправлено: нет настроек Telegram/webhook")
        elif due:
            print("self-test: уведомление пропущено намеренно")
    else:
        if state.get("failing_since"):
            started = state["failing_since"]
            try:
                down = (stamp - datetime.fromisoformat(started)).total_seconds()
                minutes = max(1, round(down / 60))
            except ValueError:
                minutes = 0
            with INCIDENTS.open("a", encoding="utf-8") as fh:
                fh.write(f"{stamp.isoformat(timespec='seconds')} ВОССТАНОВЛЕНО после {minutes} мин.\n")
            if not args.self_test:
                notify(f"✅ <b>Афиша Кургана снова доступна</b>\nПростой: {minutes} мин.")
        state["failing_since"] = None
        state["last_notified"] = None
        slowest = max(checks, key=lambda c: c["ms"])
        print(f"всё в порядке · самая медленная проверка: {slowest['name']} {slowest['ms']} мс")

    save_json(STATE, state)
    return 0 if not failed else 1


def report() -> int:
    state = load_json(STATE, {"checks": []})
    checks = state.get("checks") or []
    day_ago = now() - timedelta(days=1)
    recent = [c for c in checks if c.get("ts", "") >= day_ago.isoformat(timespec="seconds")]
    if not recent:
        print("проверок за сутки нет")
        return 0
    total = len(recent)
    ok = sum(1 for c in recent if c.get("ok"))
    uptime = round(ok / total * 100, 1)
    avg_ms = round(sum(c.get("ms") or 0 for c in recent) / total)
    last = recent[-1]
    print(f"проверок за сутки: {total} · доступность: {uptime}% · средний отклик: {avg_ms} мс")
    print(f"последняя проверка: {last['ts']} — {'ок' if last['ok'] else 'сбой: ' + ', '.join(last.get('failed') or [])}")
    if state.get("failing_since"):
        print(f"сейчас продолжается сбой с {state['failing_since']}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
