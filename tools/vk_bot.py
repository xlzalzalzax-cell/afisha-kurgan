#!/usr/bin/env python3
"""Приём пересланных сообщений в Telegram-бота (вариант Б).

    python tools/vk_bot.py            # запустить и оставить работать
    python tools/vk_bot.py --once     # забрать накопившиеся сообщения и выйти

Нужен токен бота: tools/bin/telegram.txt, первая строка — токен.
Сообщения (в том числе пересланные из ВК) сохраняются в tools/out/vk/inbox.json,
откуда их забирает tools/vk_to_drafts.py --merge.
"""

from __future__ import annotations

import argparse
import json
import sys
import time
import urllib.parse
import urllib.request
from datetime import datetime, timedelta, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parent
TOKEN_FILE = ROOT / "bin" / "telegram.txt"
INBOX = ROOT / "out" / "vk" / "inbox.json"
MEDIA = ROOT / "out" / "vk" / "media"
TZ = timezone(timedelta(hours=5))


def token() -> str | None:
    if not TOKEN_FILE.exists():
        return None
    lines = [line.strip() for line in TOKEN_FILE.read_text(encoding="utf-8-sig").splitlines() if line.strip()]
    return lines[0] if lines else None


def api(token_value: str, method: str, **params) -> dict:
    url = f"https://api.telegram.org/bot{token_value}/{method}"
    data = urllib.parse.urlencode(params).encode() if params else None
    with urllib.request.urlopen(urllib.request.Request(url, data=data), timeout=40) as resp:
        return json.loads(resp.read().decode("utf-8"))


def load_inbox() -> dict:
    if INBOX.exists():
        try:
            return json.loads(INBOX.read_text(encoding="utf-8"))
        except (ValueError, OSError):
            pass
    return {"source": "telegram", "name": "Пересланные сообщения", "venue_id": None,
            "fetched_at": "", "posts": []}


def save_inbox(data: dict) -> None:
    INBOX.parent.mkdir(parents=True, exist_ok=True)
    data["fetched_at"] = datetime.now(TZ).isoformat(timespec="seconds")
    INBOX.write_text(json.dumps(data, ensure_ascii=False, indent=1), encoding="utf-8")


def download_photo(token_value: str, file_id: str) -> str:
    try:
        info = api(token_value, "getFile", file_id=file_id)
        path = (info.get("result") or {}).get("file_path")
        if not path:
            return ""
        MEDIA.mkdir(parents=True, exist_ok=True)
        target = MEDIA / Path(path).name
        url = f"https://api.telegram.org/file/bot{token_value}/{path}"
        with urllib.request.urlopen(url, timeout=40) as resp:
            target.write_bytes(resp.read())
        return str(target)
    except Exception:  # noqa: BLE001
        return ""


def handle_updates(token_value: str, updates: list[dict], data: dict) -> int:
    added = 0
    known = {post.get("message_id") for post in data.get("posts") or []}
    for update in updates:
        message = update.get("message") or update.get("channel_post") or {}
        text = (message.get("text") or message.get("caption") or "").strip()
        if not text or len(text) < 10:
            continue
        if message.get("message_id") in known:
            continue

        image = ""
        photos = message.get("photo") or []
        if photos:
            image = download_photo(token_value, photos[-1]["file_id"])

        data.setdefault("posts", []).append({
            "message_id": message.get("message_id"),
            "text": text,
            "image": image,
            "url": "",
            "posted_at": datetime.fromtimestamp(message.get("date", 0), TZ).isoformat(timespec="seconds"),
        })
        added += 1

    if added:
        save_inbox(data)
    return added


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--once", action="store_true")
    args = ap.parse_args()

    token_value = token()
    if not token_value:
        print("нет токена: положите его в tools/bin/telegram.txt (первая строка)")
        print("как получить: tools/bin/telegram.example.txt")
        return 2

    data = load_inbox()
    offset = data.get("last_update_id", 0)
    print("бот запущен — пересылайте сообщения из чата ВК в этого бота")

    while True:
        try:
            result = api(token_value, "getUpdates", offset=offset + 1, timeout=30)
        except Exception as exc:  # noqa: BLE001
            print("нет связи с Telegram:", type(exc).__name__)
            time.sleep(5)
            if args.once:
                return 1
            continue

        updates = result.get("result") or []
        if updates:
            offset = max(u.get("update_id", offset) for u in updates)
            data["last_update_id"] = offset
            added = handle_updates(token_value, updates, data)
            if added:
                print(f"принято сообщений: {added} (всего {len(data['posts'])})")
            save_inbox(data)

        if args.once:
            print("готово")
            return 0

        time.sleep(1)


if __name__ == "__main__":
    sys.exit(main())
