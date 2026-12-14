#!/usr/bin/env python3
"""Пересобирает публичную афишу на сервере после ручных правок.

Запускать после ручной проверки QuickTickets или правок в админке:

    python tools/apply_server_changes.py

Команда не загружает файлы с компьютера; она вызывает серверную сборку
data.js по уже сохранённым данным админки.
"""

from __future__ import annotations

import json
import os
import sys
import urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parent
CREDENTIALS = ROOT / "bin" / "admin_import.json"
BASE = "https://afisha-kurgan.ru"


def api(base: str, path: str, token: str | None = None, payload: dict | None = None) -> dict:
    data = json.dumps(payload or {}, ensure_ascii=False).encode("utf-8")
    headers = {"Content-Type": "application/json"}
    if token:
        headers["X-Admin-Token"] = token
    req = urllib.request.Request(base.rstrip("/") + path, data=data, headers=headers, method="POST")
    with urllib.request.urlopen(req, timeout=180) as resp:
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
    result = api(api_base, "/deploy", token, {})
    print(f"Сервер: {result.get('url', BASE)}")
    for step in result.get("steps") or []:
        state = "OK" if step.get("ok") else "ОШИБКА"
        print(f"{state}: {step.get('step')}")
        for line in step.get("tail") or []:
            print("  " + line)
    return 0 if result.get("ok") else 1


if __name__ == "__main__":
    raise SystemExit(main())
