#!/usr/bin/env python3
"""Отправляет черновики ВК в админку на сервер и пишет журнал импорта.

    set AFISHA_ADMIN_LOGIN=admin
    set AFISHA_ADMIN_PASSWORD=...
    python tools/vk_import_server.py

    python tools/vk_import_server.py --url http://127.0.0.1:8790 --login admin --password ...

Журнал: tools/out/vk-import.log
"""

from __future__ import annotations

import argparse
import json
import os
import sys
import urllib.request
from datetime import datetime, timezone, timedelta
from pathlib import Path

ROOT = Path(__file__).resolve().parent
TZ = timezone(timedelta(hours=5))
DRAFTS = ROOT / "out" / "drafts-vk.json"
DIAGNOSTICS = ROOT / "out" / "vk-diagnostics.json"
JOURNAL = ROOT / "out" / "vk-import.log"
CREDENTIALS = ROOT / "bin" / "admin_import.json"


def post_json(url: str, payload: dict, headers: dict | None = None) -> dict:
    data = json.dumps(payload, ensure_ascii=False).encode("utf-8")
    req = urllib.request.Request(url, data=data, method="POST",
                                 headers={"Content-Type": "application/json", **(headers or {})})
    with urllib.request.urlopen(req, timeout=60) as resp:
        return json.loads(resp.read().decode("utf-8"))


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--url", default="https://afisha-kurgan.ru")
    ap.add_argument("--login", default=os.environ.get("AFISHA_ADMIN_LOGIN", ""))
    ap.add_argument("--password", default=os.environ.get("AFISHA_ADMIN_PASSWORD", ""))
    ap.add_argument("--token", default=os.environ.get("AFISHA_ADMIN_TOKEN", ""))
    ap.add_argument("--file", default=str(DRAFTS))
    ap.add_argument("--source", default="vk")
    ap.add_argument("--api-prefix", default="/admin/api")
    ap.add_argument("--replace-source", action="store_true")
    args = ap.parse_args()

    base = args.url.rstrip("/")
    token = args.token.strip()
    login, password = args.login, args.password
    if not token and (not login or not password) and CREDENTIALS.exists():
        try:
            saved = json.loads(CREDENTIALS.read_text(encoding="utf-8-sig"))
            login = login or saved.get("login", "")
            password = password or saved.get("password", "")
        except Exception:
            pass
    if not token:
        if not login or not password:
            print("нужны логин и пароль админки: --login/--password или AFISHA_ADMIN_LOGIN/AFISHA_ADMIN_PASSWORD")
            return 2
        try:
            login_data = post_json(base + args.api_prefix + "/login", {"login": login, "password": password})
            token = login_data.get("token") or ""
        except Exception as exc:  # noqa: BLE001
            print(f"не удалось войти в админку: {exc}")
            return 1
    if not token:
        print("админка не выдала токен")
        return 1

    path = Path(args.file)
    if not path.exists():
        print(f"нет файла черновиков: {path}")
        return 1
    events = json.loads(path.read_text(encoding="utf-8")).get("events") or []

    try:
        result = post_json(base + args.api_prefix + "/drafts/import",
                           {"source": args.source, "events": events, "replace_source": args.replace_source},
                           {"X-Admin-Token": token})
    except Exception as exc:  # noqa: BLE001
        print(f"не удалось импортировать черновики: {exc}")
        return 1

    diagnostics = {}
    if DIAGNOSTICS.exists():
        try:
            diagnostics = json.loads(DIAGNOSTICS.read_text(encoding="utf-8"))
        except Exception:
            diagnostics = {}

    line = (f"{datetime.now(TZ).isoformat(timespec='seconds')} | source={args.source} | "
            f"posts={len(events)} | accepted={result.get('accepted', 0)} | skipped={len(result.get('skipped') or [])}")
    if diagnostics.get("reasons"):
        line += " | reasons=" + ", ".join(f"{k}:{v}" for k, v in diagnostics["reasons"].items())
    JOURNAL.parent.mkdir(parents=True, exist_ok=True)
    with JOURNAL.open("a", encoding="utf-8") as fh:
        fh.write(line + "\n")
    print(line)

    for item in (result.get("skipped") or [])[:20]:
        print(f"  пропущен {item.get('id')}: {item.get('reason')}")
    print(f"в админке черновиков: {result.get('total', '?')}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
