#!/usr/bin/env python3
"""Локальный агент: забирает задания из админки и проверяет источники.

Админка на VPS ставит задачу в очередь. Этот агент запускается локальным
планировщиком раз в минуту, забирает задачу, запускает нужный парсер/проверку
и возвращает в админку время и результат проверки.
"""

from __future__ import annotations

import argparse
import json
import os
import shutil
import subprocess
import sys
import time
import urllib.error
import urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parent
OUT = ROOT / "out"
LOCK = OUT / "source-check-agent.lock"
LOG = OUT / "source-check-agent.log"
CREDENTIALS = ROOT / "bin" / "admin_import.json"

VK_SLUGS = {
    "src-kodnt-vk": "kodnt45",
    "src-national-vk": "national_culture45",
    "src-komo-vk": "komo45",
    "src-kokm-vk": "kokm45",
    "src-gdnt-vk": "publicgdntd",
    "src-svoboda-vk": "svobodakurgan",
}
CONCERT_SOURCES = {"src-kassir", "src-quicktickets", "src-filarmonia", "src-drama"}

VK_URL_TO_SLUG = {}
try:
    for item in json.loads((ROOT / "vk_sources.json").read_text(encoding="utf-8")).get("sources", []):
        VK_URL_TO_SLUG[(item.get("url") or "").replace("https://vk.ru/", "https://vk.com/").rstrip("/")] = item.get("id")
except Exception:
    pass


def vk_slug_for(source: dict | None) -> str:
    if not source:
        return ""
    url = (source.get("url") or "").replace("https://vk.ru/", "https://vk.com/").rstrip("/")
    return VK_URL_TO_SLUG.get(url, "")


def log(line: str) -> None:
    stamp = time.strftime("%Y-%m-%dT%H:%M:%S%z")
    text = f"{stamp} {line}"
    print(text, flush=True)
    OUT.mkdir(parents=True, exist_ok=True)
    with LOG.open("a", encoding="utf-8") as fh:
        fh.write(text + "\n")


def api(base: str, path: str, token: str | None = None, payload: dict | None = None) -> dict:
    data = json.dumps(payload, ensure_ascii=False).encode("utf-8") if payload is not None else None
    headers = {"Content-Type": "application/json"} if data else {}
    if token:
        headers["X-Admin-Token"] = token
    req = urllib.request.Request(base.rstrip("/") + path, data=data, headers=headers,
                                 method="POST" if data is not None else "GET")
    with urllib.request.urlopen(req, timeout=60) as resp:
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


def run(cmd: list[str], timeout: int, env_extra: dict | None = None) -> tuple[int, str]:
    env = os.environ.copy()
    if env_extra:
        env.update(env_extra)
    proc = subprocess.run(cmd, cwd=ROOT, env=env, text=True, capture_output=True, timeout=timeout)
    tail = ((proc.stdout or "") + "\n" + (proc.stderr or "")).strip()[-1200:]
    return proc.returncode, tail


def url_check(url: str) -> str:
    req = urllib.request.Request(url, headers={"User-Agent": "AfishaKurganSourceCheck/1.0"})
    try:
        with urllib.request.urlopen(req, timeout=25) as resp:
            return f"URL доступен, HTTP {resp.status}"
    except urllib.error.HTTPError as exc:
        return f"URL недоступен, HTTP {exc.code}"
    except Exception as exc:
        return f"URL недоступен: {type(exc).__name__}"


def run_vk(slug: str, base: str) -> str:
    node = os.environ.get("NODE") or shutil.which("node") or "node"
    py = sys.executable
    rc, out = run([node, str(ROOT / "vk_parse.mjs"), "--only", slug], 360, {"CHROME_CDP_PORT": os.environ.get("CHROME_CDP_PORT", "9334")})
    if rc != 0:
        return f"ВК: ошибка сбора ({rc}) {out[-300:]}"
    run([node, str(ROOT / "vk_events_parse.mjs"), "--only", slug], 360)
    rc2, out2 = run([py, "-X", "utf8", str(ROOT / "vk_ocr.py"), "--only", slug, "--max-images", "1"], 360)
    if rc2 != 0:
        return f"ВК: посты собраны, OCR не выполнен ({rc2}) {out2[-300:]}"
    run([py, "-X", "utf8", str(ROOT / "vk_to_drafts.py"), "--merge", "--explain"], 300)
    run([py, "-X", "utf8", str(ROOT / "vk_import_server.py"), "--url", base], 300)
    return "ВК: посты собраны, новые черновики импортированы"


def run_vk_all(base: str) -> str:
    node = os.environ.get("NODE") or shutil.which("node") or "node"
    py = sys.executable
    rc, out = run([node, str(ROOT / "vk_parse.mjs")], 600, {"CHROME_CDP_PORT": os.environ.get("CHROME_CDP_PORT", "9334")})
    if rc != 0:
        return f"ВК: ошибка сбора ({rc}) {out[-300:]}"
    run([node, str(ROOT / "vk_events_parse.mjs")], 600)
    rc2, out2 = run([py, "-X", "utf8", str(ROOT / "vk_ocr.py"), "--max-images", "1"], 600)
    if rc2 != 0:
        return f"ВК: посты собраны, OCR не выполнен ({rc2}) {out2[-300:]}"
    run([py, "-X", "utf8", str(ROOT / "vk_to_drafts.py"), "--merge", "--explain"], 300)
    run([py, "-X", "utf8", str(ROOT / "vk_import_server.py"), "--url", base], 300)
    return "ВК: посты собраны, новые черновики импортированы"


def run_concerts(base: str) -> str:
    py = sys.executable
    rc, out = run([py, "-X", "utf8", str(ROOT / "concerts_refresh.py"), "--collect", "--url", base], 1800)
    if rc != 0:
        return f"Концерты: ошибка ({rc}) {out[-300:]}"
    return "Концерты: данные обновлены"


def run_aggregators(base: str, source_id: str = "") -> str:
    py = sys.executable
    cmd = [py, "-X", "utf8", str(ROOT / "aggregators_update.py"), "--url", base]
    if source_id:
        cmd += ["--source-id", source_id]
    rc, out = run(cmd, 600)
    if rc != 0:
        return f"Агрегаторы: ошибка ({rc}) {out[-300:]}"
    return "Агрегаторы: новые события отправлены на проверку"


def run_dedupe(base: str) -> str:
    py = sys.executable
    rc, out = run([py, "-X", "utf8", str(ROOT / "dedupe_admin.py"), "--apply", "--url", base], 300)
    if rc != 0:
        return f"Дубли: ошибка ({rc}) {out[-300:]}"
    return "Дубли: проверены"


def check_request(base: str, token: str, request: dict) -> tuple[str, str]:
    source_id = request.get("source_id") or "all"
    scope = request.get("scope") or "events"
    sources = api(base.rstrip("/") + "/admin/api", "/sources", token)
    items = ((sources.get("post_items") if scope == "posts" else sources.get("items")) or [])

    if source_id == "all":
        if scope == "posts":
            notes = [url_check(s.get("url") or "") for s in items if s.get("url")]
            return "ok", f"Проверено ссылок: {len(notes)}"
        notes = [run_concerts(base)]
        notes.append(run_vk_all(base))
        notes.append(run_aggregators(base))
        notes.append(run_dedupe(base))
        for s in items:
            if s.get("id") not in CONCERT_SOURCES and s.get("id") not in VK_SLUGS and s.get("url"):
                notes.append(url_check(s["url"]))
        joined = "; ".join(notes)[:450]
        return ("error" if "ошибка" in joined.lower() else "ok"), joined

    def status_for(note: str, fallback: str = "ok") -> tuple[str, str]:
        return ("error" if "ошибка" in (note or "").lower() else fallback), note

    found = next((s for s in items if s.get("id") == source_id), None)
    if source_id in CONCERT_SOURCES:
        return status_for(run_concerts(base))
    if found and found.get("group_id") in ("events-tickets", "events-ktko"):
        return status_for(run_concerts(base))
    if source_id in VK_SLUGS:
        return status_for(run_vk(VK_SLUGS[source_id], base))
    slug = vk_slug_for(found)
    if slug:
        return "ok", run_vk(slug, base)
    if found and found.get("group_id") == "events-html":
        return "ok", run_aggregators(base, found.get("id") or "")
    if found and found.get("url"):
        return "ok", url_check(found["url"])
    return "error", "Неизвестный источник"


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--once", action="store_true")
    ap.add_argument("--url", default="https://afisha-kurgan.ru")
    ap.add_argument("--target", choices=["server", "local"], default="server",
                    help="какие задания забирать: серверные или ручные с компьютера")
    ap.add_argument("--force", action="store_true", help="снять stale lock")
    args = ap.parse_args()

    OUT.mkdir(parents=True, exist_ok=True)
    if not args.force and LOCK.exists() and time.time() - LOCK.stat().st_mtime < 3600:
        print("agent lock active", flush=True)
        return 0
    LOCK.write_text(str(os.getpid()), encoding="utf-8")
    try:
        login, password = credentials()
        if not login or not password:
            log("нет логина/пароля админки")
            return 2
        root = args.url.rstrip("/")
        api_base = root + "/admin/api"
        token = api(api_base, "/login", payload={"login": login, "password": password})["token"]
        req = api(api_base, f"/sources/check-next?target={args.target}", token).get("request")
        if not req:
            return 0
        log(f"задача {req.get('id')}: {req.get('source_id')} ({req.get('scope')})")
        status, note = ("ok", "")
        try:
            status, note = check_request(root, token, req)
        except Exception as exc:
            status, note = "error", f"{type(exc).__name__}: {exc}"[:450]
            log(f"ошибка: {note}")
        api(api_base, "/sources/check-result", token,
            {"request_id": req.get("id"), "status": status, "note": note})
        log(f"результат: {status} {note}")
        return 0
    finally:
        try:
            LOCK.unlink()
        except Exception:
            pass


if __name__ == "__main__":
    sys.exit(main())
