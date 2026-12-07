#!/usr/bin/env python3
"""Управление UptimeRobot: монитор для афиши и публичная страница статуса.

    python tools/uptimerobot.py --key <API_KEY> list
    python tools/uptimerobot.py --key <API_KEY> create
    python tools/uptimerobot.py --key <API_KEY> pause
    python tools/uptimerobot.py --key <API_KEY> resume
    python tools/uptimerobot.py --key <API_KEY> delete
    python tools/uptimerobot.py --key <API_KEY> status-page

Ключ: uptimerobot.com → My Settings → API Settings → Main API key.
Ключ можно положить в tools/bin/uptimerobot.txt (одна строка), тогда --key не нужен.
"""

from __future__ import annotations

import argparse
import json
import sys
import urllib.parse
import urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parent
KEY_FILE = ROOT / "bin" / "uptimerobot.txt"
API = "https://api.uptimerobot.com/v2/"

TARGET = "https://85.198.101.95.nip.io/health.txt"
FRIENDLY = "Афиша Кургана"
INTERVAL = 300  # 5 минут — минимум бесплатного тарифа


def api_key(args) -> str:
    if args.key:
        return args.key.strip().lstrip("\ufeff")
    if KEY_FILE.exists():
        return KEY_FILE.read_text(encoding="utf-8-sig").strip()
    sys.exit("нужен ключ: --key или tools/bin/uptimerobot.txt")


def call(method: str, key: str, **fields) -> dict:
    payload = {"api_key": key, "format": "json", **fields}
    data = urllib.parse.urlencode(payload).encode()
    req = urllib.request.Request(API + method, data=data)
    with urllib.request.urlopen(req, timeout=25) as resp:
        return json.loads(resp.read().decode("utf-8"))


def find_monitor(key: str) -> dict | None:
    data = call("getMonitors", key)
    if data.get("stat") != "ok":
        sys.exit(f"UptimeRobot ответил ошибкой: {data.get('error') or data}")
    for monitor in data.get("monitors") or []:
        if monitor.get("friendly_name") == FRIENDLY:
            return monitor
    return None


def show(monitor: dict) -> None:
    statuses = {0: "пауза", 1: "не проверялся", 2: "работает", 8: "кажется, упал", 9: "упал"}
    print(f"монитор «{monitor.get('friendly_name')}» id={monitor.get('id')}")
    print(f"  адрес: {monitor.get('url')}")
    print(f"  состояние: {statuses.get(monitor.get('status'), monitor.get('status'))}")
    print(f"  интервал: {int(monitor.get('interval') or 0) // 60} мин")
    print(f"  доступность: {monitor.get('custom_uptime_ratio') or '—'}%")


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--key", default="")
    ap.add_argument("--url", default=TARGET)
    ap.add_argument("--id", default="")
    ap.add_argument("command", choices=["list", "create", "edit", "setup", "pause", "resume", "delete", "status-page"])
    args = ap.parse_args()
    key = api_key(args)

    if args.command == "list":
        data = call("getMonitors", key)
        if data.get("stat") != "ok":
            sys.exit(f"ошибка: {data.get('error') or data}")
        monitors = data.get("monitors") or []
        if not monitors:
            print("мониторов нет")
        for monitor in monitors:
            show(monitor)
            print()
        return 0

    if args.command == "setup":
        contacts = []
        data = call("getAlertContacts", key)
        for contact in (data.get("alert_contacts") or []):
            contacts.append(f"{contact['id']}_0_0")
        alert_field = "-".join(contacts) if contacts else ""

        monitor = find_monitor(key)
        if monitor:
            monitor_id = monitor["id"]
            fields = dict(id=monitor_id, url=args.url, friendly_name=FRIENDLY,
                          interval=INTERVAL, timeout=15, http_method=1)
            if alert_field:
                fields["alert_contacts"] = alert_field
            data = call("editMonitor", key, **fields)
            if data.get("stat") != "ok":
                sys.exit(f"не удалось изменить монитор: {data.get('error') or data}")
            print("монитор обновлён:", monitor_id)
        else:
            fields = dict(type=1, url=args.url, friendly_name=FRIENDLY, interval=INTERVAL, timeout=15, http_method=1)
            if alert_field:
                fields["alert_contacts"] = alert_field
            data = call("newMonitor", key, **fields)
            if data.get("stat") != "ok":
                sys.exit(f"не удалось создать монитор: {data.get('error') or data}")
            monitor_id = (data.get("monitor") or {}).get("id")
            print("монитор создан:", monitor_id)

        print(f"контактов для уведомлений: {len(contacts)}")

        psp = call("newPSP", key, friendly_name="Афиша Кургана — статус", monitors=monitor_id, type=1, sort=2)
        if psp.get("stat") == "ok":
            info = psp.get("psp") or {}
            print("страница статуса:", info.get("url") or info.get("id"))
        else:
            print("страница статуса:", psp.get("error", {}).get("message") if isinstance(psp.get("error"), dict) else psp.get("error") or "уже существует")

        data = call("getMonitors", key, monitors=monitor_id, custom_uptime_ratios="1-7-30")
        for item in data.get("monitors") or []:
            show(item)
        return 0

    if args.command == "edit":
        if not args.id:
            sys.exit("нужен --id монитора (см. list)")
        data = call("editMonitor", key, id=args.id, url=args.url,
                    friendly_name=FRIENDLY, interval=INTERVAL, timeout=15, http_method=1)
        if data.get("stat") != "ok":
            sys.exit(f"не удалось изменить: {data.get('error') or data}")
        print("монитор обновлён")
        data = call("getMonitors", key, monitors=args.id, custom_uptime_ratios="1-7-30")
        for monitor in data.get("monitors") or []:
            show(monitor)
        return 0

    if args.command == "create":
        if find_monitor(key):
            print("монитор уже создан")
            show(find_monitor(key))
            return 0
        data = call("newMonitor", key, type=1, url=args.url, friendly_name=FRIENDLY,
                    interval=INTERVAL, timeout=15, http_method=1)
        if data.get("stat") != "ok":
            sys.exit(f"не удалось создать: {data.get('error') or data}")
        print("монитор создан:", data.get("monitor", {}).get("id"))
        monitor = find_monitor(key)
        if monitor:
            show(monitor)
        return 0

    monitor = find_monitor(key)
    if not monitor:
        sys.exit("монитор не найден — сначала create")
    monitor_id = monitor["id"]

    if args.command == "pause":
        data = call("editMonitor", key, id=monitor_id, status=0)
    elif args.command == "resume":
        data = call("editMonitor", key, id=monitor_id, status=1)
    elif args.command == "delete":
        data = call("deleteMonitor", key, id=monitor_id)
    else:
        # публичная страница статуса со всеми мониторами
        data = call("newPSP", key, friendly_name="Афиша Кургана — статус", monitors=monitor_id,
                    type=1, custom_domain="", password="", sort=2)
        if data.get("stat") == "ok":
            psp = data.get("psp", {})
            print("страница статуса:", psp.get("url") or psp.get("id"))
            return 0

    if data.get("stat") != "ok":
        sys.exit(f"ошибка: {data.get('error') or data}")
    print(f"готово: {args.command}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
