#!/usr/bin/env python3
"""Технический контроль проекта: файлы, конфиги, API и задачи планировщика.

Запуск:
    python tools/check_project.py
    python tools/check_project.py --no-tasks
"""

from __future__ import annotations

import argparse
import json
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
TOOLS = ROOT / "tools"

REQUIRED_FILES = [
    "app/index.html", "app/js/app.js", "app/js/store.js", "app/js/map.js",
    "app/admin/index.html", "app/admin/admin.js", "app/admin/admin.css",
    "app/org/index.html", "app/org/org.js", "app/org/org.css",
    "app/data/events.json", "app/data/venues.json", "app/data/data.js",
    "tools/admin_server.py", "tools/build_data.py", "tools/serve.py",
    "tools/parse_kassir.py", "tools/parse_qt.mjs", "tools/parse_afisha.py",
    "tools/cinema_update.py", "tools/concerts_refresh.py", "tools/aggregators_update.py",
    "tools/parse_proschools.py", "tools/quicktickets-manual.cmd",
    "tools/quicktickets_manual.py", "tools/apply-server-changes.cmd",
    "tools/apply_server_changes.py",
    "tools/event_rules.py", "tools/dedupe_admin.py", "tools/dedupe-admin.cmd",
    "tools/vk_parse.mjs", "tools/vk_events_parse.mjs", "tools/vk_ocr.py",
    "tools/vk_to_drafts.py", "tools/vk_import_server.py",
    "tools/source_check_agent.py", "tools/source_groups.json", "tools/vk_sources.json",
    "tools/monitor.py", "tools/digest.py", "tools/push_reminders.py",
    "tools/venue_report.py", "tools/venue_report_pdf.py",
    "tools/fix-tasks.cmd", "tools/run-hidden.vbs", "tools/run_automation.sh",
    "docs/server-automation.md",
    "tools/deploy/publish.py", "tools/deploy/remote.py",
    "CODE_MAP.md", "tools/README.md",
]

EXPECTED_API_MARKERS = [
    '"/api/sources"', '"/api/sources/check"', '"/api/source-groups"',
    '"/api/drafts/import"', '"/api/update"', '"/api/status"',
    '"/api/deploy"', '"/api/state"', '"/api/venues/save"',
    '"/api/organizers"', '"/api/stats"',
]

EXPECTED_TASKS = [
    "Afisha Kurgan monitor", "Afisha Kurgan VK", "Afisha Kurgan concerts",
    "Afisha Kurgan aggregators", "Afisha Kurgan dedupe", "Afisha Kurgan source agent",
    "Afisha Kurgan digest", "Afisha Kurgan venue report",
    "Afisha Kurgan push reminders", "Afisha Kurgan push soon",
]


def ok(text: str) -> None:
    print(f"OK   {text}")


def warn(text: str) -> None:
    print(f"WARN {text}")


def fail(text: str) -> None:
    print(f"FAIL {text}")


def read_json(path: Path):
    return json.loads(path.read_text(encoding="utf-8"))


def check_files() -> bool:
    good = True
    for rel in REQUIRED_FILES:
        path = ROOT / rel
        if path.exists():
            ok(f"file {rel}")
        else:
            fail(f"нет файла {rel}")
            good = False
    return good


def check_configs() -> bool:
    good = True
    groups_path = TOOLS / "source_groups.json"
    try:
        groups = read_json(groups_path).get("groups", [])
        ids = [g.get("id") for g in groups]
        for group in groups:
            if not group.get("id") or not group.get("parser") or not isinstance(group.get("rules"), dict):
                fail(f"группа источника неполная: {group}")
                good = False
        if len(ids) != len(set(ids)):
            fail("дубли id в source_groups.json")
            good = False
        ok(f"групп правил: {len(groups)}")
    except Exception as exc:
        fail(f"source_groups.json: {exc}")
        good = False

    try:
        vk = read_json(TOOLS / "vk_sources.json").get("sources", [])
        if not vk:
            fail("vk_sources.json пуст")
            good = False
        else:
            ok(f"ВК-источников: {len(vk)}")
    except Exception as exc:
        fail(f"vk_sources.json: {exc}")
        good = False

    for name in ("title_overrides.json", "genre_overrides.json"):
        try:
            read_json(TOOLS / name)
            ok(f"конфиг {name}")
        except Exception as exc:
            fail(f"{name}: {exc}")
            good = False
    return good


def check_data() -> bool:
    good = True
    try:
        events = read_json(ROOT / "app/data/events.json").get("events", [])
        venues = read_json(ROOT / "app/data/venues.json").get("venues", [])
        ids = [e.get("id") for e in events]
        if len(ids) != len(set(ids)):
            fail("дубли id в events.json")
            good = False
        if not events or not venues:
            fail("events.json или venues.json пусты")
            good = False
        else:
            ok(f"событий: {len(events)}, площадок: {len(venues)}")
    except Exception as exc:
        fail(f"данные: {exc}")
        good = False
    return good


def check_api() -> bool:
    source = (TOOLS / "admin_server.py").read_text(encoding="utf-8")
    good = True
    for marker in EXPECTED_API_MARKERS:
        if marker in source:
            ok(f"API {marker}")
        else:
            fail(f"API-маршрут отсутствует: {marker}")
            good = False
    return good


def check_tasks() -> bool:
    if sys.platform != "win32":
        warn("задачи планировщика проверяются только на Windows")
        return True
    ps = (
        "$t = Get-ScheduledTask -TaskName 'Afisha Kurgan*' -ErrorAction SilentlyContinue"
        " | Select-Object TaskName,State,@{n='Action';e={($_.Actions | ForEach-Object { $_.Execute + ' ' + $_.Arguments }) -join '; '}}"
        " | ConvertTo-Json -Compress; if ($null -eq $t) { '[]' } else { $t }"
    )
    try:
        out = subprocess.run(["powershell.exe", "-NoProfile", "-Command", ps],
                             capture_output=True, text=True, timeout=60, encoding="utf-8")
        data = json.loads(out.stdout.strip() or "[]")
        if isinstance(data, dict):
            data = [data]
        found = {item.get("TaskName"): item for item in data}
    except Exception as exc:
        warn(f"не удалось проверить задачи: {exc}")
        return True
    good = True
    for name in EXPECTED_TASKS:
        item = found.get(name)
        if not item:
            fail(f"задача отсутствует: {name}")
            good = False
            continue
        action = item.get("Action") or ""
        if "run-hidden.vbs" in action:
            ok(f"задача {name} скрытая")
        else:
            warn(f"задача {name} запускает .cmd напрямую: {action[:120]}")
    return good


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--no-tasks", action="store_true")
    args = ap.parse_args()

    results = [check_files(), check_configs(), check_data(), check_api()]
    if not args.no_tasks:
        results.append(check_tasks())
    print("\nИтог:", "в порядке" if all(results) else "есть замечания")
    return 0 if all(results) else 1


if __name__ == "__main__":
    raise SystemExit(main())
