#!/usr/bin/env python3
"""Проверка API админки на временной копии данных.

    python tools/test_admin_api.py

Поднимает tools/admin_server.py на отдельном порту с временными каталогами,
проходит сценарии публикации/правки/создания/отклонения и печатает итог.
Рабочие данные в app/data при этом не меняются.
"""

from __future__ import annotations

import json
import os
import shutil
import subprocess
import sys
import tempfile
import time
import urllib.error
import urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parent
PROJECT = ROOT.parent
PORT = 8791
TOKEN = "test-token-123"
BASE = f"http://127.0.0.1:{PORT}"

passed = 0
failed: list[str] = []


def check(name: str, cond: bool, extra: str = "") -> None:
    global passed
    if cond:
        passed += 1
        print(f"  ✓ {name}")
    else:
        failed.append(name + (f" — {extra}" if extra else ""))
        print(f"  ✗ {name}{' — ' + extra if extra else ''}")


def call(path: str, method: str = "GET", body: dict | None = None, token: str = TOKEN):
    data = json.dumps(body).encode() if body is not None else None
    req = urllib.request.Request(
        BASE + path, data=data, method=method,
        headers={"X-Admin-Token": token, "Content-Type": "application/json"},
    )
    try:
        with urllib.request.urlopen(req, timeout=10) as resp:
            return resp.status, json.loads(resp.read() or b"{}")
    except urllib.error.HTTPError as exc:
        return exc.code, json.loads(exc.read() or b"{}")


def wait_ready(timeout: float = 15.0) -> bool:
    deadline = time.time() + timeout
    while time.time() < deadline:
        try:
            with urllib.request.urlopen(BASE + "/api/health", timeout=2) as resp:
                if resp.status == 200:
                    return True
        except Exception:  # noqa: BLE001
            time.sleep(0.3)
    return False


def main() -> int:
    # Рабочий каталог можно задать аргументом или переменной окружения:
    # в песочнице системный %TEMP% бывает недоступен для записи.
    work = Path(sys.argv[1] if len(sys.argv) > 1 else os.environ.get("AFISHA_TEST_DIR") or tempfile.mkdtemp(prefix="afisha-admin-test-"))
    work.mkdir(parents=True, exist_ok=True)
    tmp = work if work.name else work
    data_dir = tmp / "data"
    out_dir = tmp / "out"
    for folder in (data_dir, out_dir):
        if folder.exists():
            shutil.rmtree(folder)
    data_dir.mkdir(parents=True)
    out_dir.mkdir(parents=True)

    shutil.copy(PROJECT / "app" / "data" / "events.json", data_dir / "events.json")
    shutil.copy(PROJECT / "app" / "data" / "venues.json", data_dir / "venues.json")

    draft = {
        "id": "ev-test-draft-1",
        "title": "Тестовый концерт",
        "genre": "Концерт",
        "date_start": "2026-12-20T18:00:00+05:00",
        "venue_id": "ven-filarmonia",
        "hall": "Камерный зал",
        "price_min": 500, "price_max": 700, "is_free": False,
        "age_limit": "6+", "description": "Черновик из парсера",
        "image_url": None, "ticket_url": "https://example.com/ticket",
        "ticket_partner": "QuickTickets", "source": "filarmonia",
        "source_url": "https://example.com/event", "tags": ["Пушкинская карта"],
        "status": "draft", "created_at": "2026-12-05T10:00:00+05:00",
        "updated_at": "2026-12-05T10:00:00+05:00",
    }
    (out_dir / "drafts.json").write_text(
        json.dumps({"generated_at": "2026-12-05T10:00:00+05:00", "count": 1, "events": [draft]}, ensure_ascii=False),
        encoding="utf-8",
    )

    # пользователь для проверки входа по логину
    subprocess.run(
        [sys.executable, "-X", "utf8", str(ROOT / "admin_server.py"),
         "--add-user", "anna", "--password", "secret123", "--name", "Анна",
         "--data-dir", str(data_dir), "--out-dir", str(out_dir)],
        check=True, capture_output=True, text=True,
    )

    proc = subprocess.Popen(
        [sys.executable, "-X", "utf8", str(ROOT / "admin_server.py"),
         "--port", str(PORT), "--data-dir", str(data_dir), "--out-dir", str(out_dir), "--token", TOKEN],
        stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True,
    )
    try:
        if not wait_ready():
            print("Сервер не поднялся")
            try:
                _, err = proc.communicate(timeout=5)
            except subprocess.TimeoutExpired:
                proc.kill()
                err = ""
            print((err or "").strip())
            return 1

        print("\n1. Состояние и авторизация")
        code, _ = call("/api/state", token="wrong")
        check("без верного токена — 401", code == 401, f"код {code}")
        code, state = call("/api/state")
        check("состояние отдаётся", code == 200 and "drafts" in state)
        base_published = len(state["published"])
        check("черновик виден", len(state["drafts"]) == 1, str(len(state["drafts"])))
        check("площадки пришли", len(state["venues"]) == len(json.loads((data_dir / "venues.json").read_text(encoding="utf-8"))["venues"]))
        check("счётчики посчитаны", state["counts"]["published"] == base_published)

        print("\n1b. Вход по логину и сессии")
        code, _ = call("/api/login", "POST", {"login": "anna", "password": "неверный"})
        check("неверный пароль — 401", code == 401, f"код {code}")
        code, session = call("/api/login", "POST", {"login": "anna", "password": "secret123"})
        check("вход по логину и паролю", code == 200 and bool(session.get("token")), str(session)[:90])
        check("в ответе имя пользователя", session.get("name") == "Анна", str(session.get("name")))
        code, me = call("/api/me", token=session.get("token", ""))
        check("/api/me отдаёт вошедшего", code == 200 and me.get("user", {}).get("login") == "anna", str(me)[:120])
        user_token = session.get("token", "")
        code, _ = call("/api/state", token=user_token)
        check("сессионный токен даёт доступ", code == 200)
        code, _ = call("/api/logout", "POST", {"token": user_token}, token=user_token)
        check("выход выполняется", code == 200)
        code, _ = call("/api/state", token=user_token)
        check("после выхода токен не работает", code == 401, f"код {code}")
        # для дальнейших шагов входим заново — журнал должен помнить, кто публиковал
        _, session = call("/api/login", "POST", {"login": "anna", "password": "secret123"})
        user_token = session.get("token", "")

        print("\n2. Публикация черновика")
        code, res = call("/api/status", "POST", {"id": "ev-test-draft-1", "status": "published"}, token=user_token)
        check("публикация 200", code == 200, str(res))
        _, state = call("/api/state")
        check("событие попало в опубликованные", len(state["published"]) == base_published + 1)
        check("черновик исчез из черновиков", len(state["drafts"]) == 0)
        events = json.loads((data_dir / "events.json").read_text(encoding="utf-8"))["events"]
        check("записано в events.json", any(e["id"] == "ev-test-draft-1" for e in events))
        check("статус published", next(e for e in events if e["id"] == "ev-test-draft-1")["status"] == "published")

        print("\n3. Правка опубликованного")
        code, res = call("/api/update", "POST", {"id": "ev-test-draft-1", "fields": {
            "title": "Тестовый концерт (правка)", "price_min": 600, "price_max": 900, "is_free": False,
        }})
        check("правка 200", code == 200, str(res))
        events = json.loads((data_dir / "events.json").read_text(encoding="utf-8"))["events"]
        edited = next(e for e in events if e["id"] == "ev-test-draft-1")
        check("название обновилось", edited["title"] == "Тестовый концерт (правка)")
        check("цена обновилась", (edited["price_min"], edited["price_max"]) == (600, 900))

        print("\n4. Валидация")
        code, res = call("/api/update", "POST", {"id": "ev-test-draft-1", "fields": {"price_min": 9999}})
        check("частичная правка «от» больше «до» — 400", code == 400, str(res))
        code, res = call("/api/update", "POST", {"id": "ev-test-draft-1", "fields": {"price_min": 100, "price_max": 50}})
        check("явная пара «от» > «до» — 400", code == 400, str(res))
        code, res = call("/api/update", "POST", {"id": "ev-test-draft-1", "fields": {"is_free": True}})
        check("бесплатное с ценой — 400", code == 400, str(res))
        code, res = call("/api/update", "POST", {"id": "ev-test-draft-1", "fields": {"title": ""}})
        check("пустое название — 400", code == 400, str(res))
        code, res = call("/api/create", "POST", {"fields": {"title": "Без площадки", "date_start": "2026-12-21T19:00:00+05:00"}})
        check("создание без площадки — 400", code == 400, str(res))

        print("\n5. Ручное событие (бар)")
        before = len(state["published"])
        code, created = call("/api/create", "POST", {"fields": {
            "title": "Вечер в «Свободе»", "date_start": "2026-12-19T20:00:00+05:00",
            "venue_id": "ven-filarmonia", "genre": "Концерт", "price_min": 1900, "price_max": 1900,
            "ticket_url": "https://example.com/bar", "description": "Добавлено вручную",
            "tags": "Концерт",
        }})
        check("создание 200", code == 200, str(created))
        check("id сгенерирован", str(created.get("id", "")).startswith("ev-manual-"), str(created.get("id")))
        _, state = call("/api/state")
        check("событие появилось", len(state["published"]) == before + 1)
        check("источник manual", next(e for e in state["published"] if e["id"] == created["id"])["source"] == "manual")

        print("\n6. Отклонение")
        code, res = call("/api/status", "POST", {"id": created["id"], "status": "rejected"})
        check("отклонение 200", code == 200, str(res))
        _, state = call("/api/state")
        check("событие убрано", all(e["id"] != created["id"] for e in state["published"]))
        rejected = json.loads((out_dir / "rejected.json").read_text(encoding="utf-8"))["ids"]
        check("id в rejected.json", created["id"] in rejected)

        print("\n7. Экспорт xlsx")
        code, res = call("/api/export", "POST")
        check("экспорт 200", code == 200, str(res))
        xlsx = Path(res.get("file", ""))
        check("файл создан", xlsx.exists() and xlsx.suffix == ".xlsx", str(xlsx))

        print("\n8. Журнал изменений")
        log = (out_dir / "admin-log.jsonl").read_text(encoding="utf-8").strip().splitlines()
        actions = [json.loads(line)["action"] for line in log]
        for action in ("publish", "update", "create", "reject", "export"):
            check(f"в журнале есть «{action}»", action in actions, ", ".join(actions))

        log_users = [json.loads(line).get("user") for line in log]
        check("в журнале записан автор действия", "anna" in log_users, ", ".join(map(str, log_users)))
    finally:
        proc.terminate()
        try:
            proc.wait(timeout=5)
        except subprocess.TimeoutExpired:
            proc.kill()
        shutil.rmtree(tmp, ignore_errors=True)

    print(f"\n{'✗' if failed else '✓'} API админки: {passed} прошло, {len(failed)} упало")
    if failed:
        for f in failed:
            print("  ✗", f)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
