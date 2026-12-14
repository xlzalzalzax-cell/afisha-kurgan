#!/usr/bin/env python3
"""Ручная проверка QuickTickets с компьютера.

Команда ставит задание в админке (метка local) и сразу забирает его локальным
агентом. Никаких задач Windows и автоматического запуска нет.

    python tools/quicktickets_manual.py

После успешной проверки запустите tools/apply-server-changes.cmd, чтобы
пересобрать публичную афишу на сервере.
"""

from __future__ import annotations

import json
import os
import subprocess
import sys
import urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parent
CREDENTIALS = ROOT / "bin" / "admin_import.json"
BASE = "https://afisha-kurgan.ru"


def api(base: str, path: str, token: str | None = None, payload: dict | None = None) -> dict:
    data = json.dumps(payload, ensure_ascii=False).encode("utf-8") if payload is not None else None
    headers = {"Content-Type": "application/json"} if data else {}
    if token:
        headers["X-Admin-Token"] = token
    req = urllib.request.Request(base.rstrip("/") + path, data=data, headers=headers,
                                 method="POST" if data is not None else "GET")
    with urllib.request.urlopen(req, timeout=40) as resp:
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


def main() -> int:
    login, password = credentials()
    if not login or not password:
        print("Нет логина/пароля админки в tools/bin/admin_import.json")
        return 2
    api_base = BASE + "/admin/api"
    token = api(api_base, "/login", payload={"login": login, "password": password})["token"]

    request = api(api_base, "/sources/check", token,
                  {"id": "src-quicktickets", "scope": "events", "target": "local"})["request"]
    print(f"Задание QuickTickets: {request.get('id')} ({request.get('target')})")
    print("Запускаю локальный сбор QuickTickets…")

    result = subprocess.run([
        sys.executable, "-X", "utf8", str(ROOT / "source_check_agent.py"),
        "--once", "--target", "local", "--url", BASE,
    ], cwd=ROOT)
    if result.returncode != 0:
        print("Проверка завершилась с ошибкой. Смотрите tools/out/source-check-agent.log.")
        return result.returncode

    state = api(api_base, "/sources", token)
    source = next((s for s in state.get("items") or [] if s.get("id") == "src-quicktickets"), {})
    print("Результат:", source.get("last_check_status") or "неизвестно")
    if source.get("last_check_note"):
        print(" ", source.get("last_check_note"))
    print("Теперь запустите tools/apply-server-changes.cmd, чтобы обновить публичную афишу на сервере.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
