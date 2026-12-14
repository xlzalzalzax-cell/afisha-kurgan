#!/usr/bin/env python3
"""Проверка дублей в админке по общим правилам event_rules.

    python tools/dedupe_admin.py            # только показать
    python tools/dedupe_admin.py --apply    # убрать худшую запись в корзину

Сравниваются опубликованные события и черновики. Записи-копии для
административной проверки (source=review) в сравнении не участвуют.
Пара считается дублем, если совпали площадка и день, время отличается не
более чем на 30 минут, а названия похожи по общим правилам.
"""

from __future__ import annotations

import argparse
import json
import os
import sys
import urllib.request
from collections import defaultdict
from pathlib import Path

from event_rules import is_duplicate, pick_richer, similarity

ROOT = Path(__file__).resolve().parent
CREDENTIALS = ROOT / "bin" / "admin_import.json"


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


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--apply", action="store_true")
    ap.add_argument("--url", default="https://afisha-kurgan.ru")
    args = ap.parse_args()

    login, password = credentials()
    if not login or not password:
        print("нет логина/пароля админки", file=sys.stderr)
        return 2
    base = args.url.rstrip("/") + "/admin/api"
    token = api(base, "/login", payload={"login": login, "password": password})["token"]
    state = api(base, "/state", token)
    rows = []
    for event in state.get("published") or []:
        item = dict(event)
        item["status"] = "published"
        rows.append(item)
    for event in state.get("drafts") or []:
        if event.get("source") == "review":
            continue
        item = dict(event)
        item["status"] = "draft"
        rows.append(item)

    by_day: dict[tuple, list[dict]] = defaultdict(list)
    for event in rows:
        by_day[((event.get("venue_id") or ""), (event.get("date_start") or "")[:10])].append(event)

    pairs: list[tuple[dict, dict]] = []
    for group in by_day.values():
        if len(group) < 2:
            continue
        group.sort(key=lambda e: e.get("date_start") or "")
        used = set()
        for i in range(len(group)):
            for j in range(i + 1, len(group)):
                a, b = group[i], group[j]
                if a["id"] in used or b["id"] in used:
                    continue
                if not is_duplicate(a, b):
                    continue
                keep, remove = pick_richer(a, b)
                used.add(remove["id"])
                pairs.append((keep, remove))

    print(f"событий: {len(rows)} | дублей: {len(pairs)}")
    for keep, remove in pairs:
        print(f"  оставить: {keep['title']} | {keep['date_start'][:16]} | {keep['source']}")
        print(f"  убрать:   {remove['title']} | {remove['date_start'][:16]} | {remove['source']} | сходство {similarity(keep['title'], remove['title']):.2f}")
    if not args.apply:
        print("dry-run: изменения не применены")
        return 0
    for keep, remove in pairs:
        try:
            api(base, "/status", token, {
                "id": remove["id"], "status": "rejected",
                "reason": f"дубль события «{keep['title']}»",
            })
            print(f"убрано: {remove['id']}")
        except Exception as exc:
            print(f"не удалось убрать {remove['id']}: {exc}", file=sys.stderr)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
