#!/usr/bin/env python3
"""Дайджест изменений афиши: что нового, что поменялось, что исчезло.

    python tools/digest.py              # отчёт + обновить снимок
    python tools/digest.py --no-save    # только показать, снимок не трогать

Отчёт складывается в tools/out/digest-ГГГГ-ММ-ДД.md — его удобно открыть
и за пару минут решить, что публиковать. Запуск раз в 3–4 дня:
см. tools/digest.cmd и раздел «Проверка раз в 3–4 дня» в README.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import os
import sys
from datetime import datetime, timezone, timedelta
from pathlib import Path

ROOT = Path(__file__).resolve().parent
PROJECT = ROOT.parent
DATA = Path(os.environ.get("AFISHA_DATA_DIR") or (PROJECT / "app" / "data"))
if not DATA.exists():
    DATA = Path("/var/www/afisha/data")
OUT = ROOT / "out"
TZ = timezone(timedelta(hours=5))
SNAPSHOT = OUT / "snapshot.json"

DRAFT_FILES = ("drafts.json", "drafts-kassir.json", "drafts-vk.json")


def now() -> datetime:
    return datetime.now(TZ)


def load(path: Path, key: str = "events") -> list[dict]:
    if not path.exists():
        return []
    try:
        return json.loads(path.read_text(encoding="utf-8")).get(key, [])
    except (json.JSONDecodeError, OSError):
        return []


def collect() -> dict:
    published = load(DATA / "events.json")
    drafts: dict[str, dict] = {}
    for name in DRAFT_FILES:
        for event in load(OUT / name):
            drafts.setdefault(event.get("id"), event)
    published_ids = {e.get("id") for e in published}
    rejected_ids = set(load(OUT / "rejected.json", "ids"))
    pending = {i: e for i, e in drafts.items() if i not in published_ids and i not in rejected_ids}
    rejected = rejected_ids
    return {"published": published, "drafts": list(pending.values()), "rejected": len(rejected)}


def fingerprint(event: dict) -> str:
    fields = (
        event.get("title"), event.get("date_start"), event.get("price_min"),
        event.get("price_max"), event.get("is_free"), event.get("status"),
        event.get("venue_id"),
    )
    return hashlib.sha1("|".join(str(f) for f in fields).encode("utf-8")).hexdigest()[:12]


def index(events: list[dict]) -> dict[str, dict]:
    return {e["id"]: {"hash": fingerprint(e), "event": e} for e in events if e.get("id")}


def short(event: dict) -> str:
    when = (event.get("date_start") or "")[:16].replace("T", " ")
    price = "бесплатно" if event.get("is_free") else (
        f"{event.get('price_min')} ₽" if event.get("price_min") else "цена не указана")
    return f"{when} · {event.get('title', '(без названия)')} — {price} · `{event.get('venue_id')}`"


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--no-save", action="store_true")
    ap.add_argument("--no-dedupe", action="store_true", help="не искать дубли перед отчётом")
    ap.add_argument("--no-import", action="store_true", help="не забирать заявки площадок")
    args = ap.parse_args()

    # перед отчётом чистим дубли: менее полные записи уезжают в черновики
    if not args.no_dedupe:
        import os
        import subprocess
        env = {**os.environ, "PYTHONIOENCODING": "utf-8"}
        result = subprocess.run(
            [sys.executable, str(ROOT / "dedupe_events.py")],
            capture_output=True, text=True, encoding="utf-8", errors="replace", env=env,
        )
        out = (result.stdout or "").strip()
        if out:
            print(out)
        if result.returncode != 0:
            print("проверка дублей не удалась:", (result.stderr or "").strip()[:200])

    # заявки площадок: тянем с сервера, если есть токен
    if not args.no_import:
        import os
        import subprocess
        token = os.environ.get("AFISHA_ANALYTICS_TOKEN", "")
        token_file = ROOT / "bin" / "analytics-token.txt"
        if not token and token_file.exists():
            token = token_file.read_text(encoding="utf-8-sig").strip()
        if token:
            url = os.environ.get("AFISHA_ANALYTICS_URL", "https://85.198.101.95.nip.io")
            env = {**os.environ, "PYTHONIOENCODING": "utf-8"}
            result = subprocess.run(
                [sys.executable, str(ROOT / "import_submissions.py"), "--token", token, "--url", url],
                capture_output=True, text=True, encoding="utf-8", errors="replace", env=env,
            )
            out = (result.stdout or "").strip()
            if out:
                print(out)
            if result.returncode != 0:
                print("заявки не забраны:", (result.stderr or out)[:200])

    current = collect()
    prev = json.loads(SNAPSHOT.read_text(encoding="utf-8")) if SNAPSHOT.exists() else {}
    prev_pub = prev.get("published", {})
    prev_drafts = prev.get("drafts", {})

    now_pub = index(current["published"])
    now_drafts = index(current["drafts"])

    new_published = [now_pub[i]["event"] for i in now_pub.keys() - prev_pub.keys()]
    gone_published = [prev_pub[i]["event"] for i in prev_pub.keys() - now_pub.keys()]
    changed = [
        now_pub[i]["event"] for i in now_pub.keys() & prev_pub.keys()
        if now_pub[i]["hash"] != prev_pub[i]["hash"]
    ]
    new_drafts = [now_drafts[i]["event"] for i in now_drafts.keys() - prev_drafts.keys()]
    gone_drafts = [prev_drafts[i]["event"] for i in prev_drafts.keys() - now_drafts.keys()]

    today = now()
    lines = [
        f"# Дайджест афиши · {today:%d.%m.%Y %H:%M}",
        "",
        f"Опубликовано: **{len(current['published'])}** · "
        f"ждут проверки: **{len(current['drafts'])}** · отклонено ранее: {current['rejected']}",
        "",
    ]

    def section(title: str, items: list[dict], empty: str) -> None:
        lines.append(f"## {title}")
        if items:
            for event in sorted(items, key=lambda e: e.get("date_start") or ""):
                lines.append(f"- {short(event)}")
        else:
            lines.append(f"_{empty}_")
        lines.append("")

    section("Новые черновики", new_drafts, "новых черновиков нет")

    duplicates = [e for e in current["drafts"] if e.get("review_reason")]
    if duplicates:
        lines.append("## Дубли на проверке")
        for event in sorted(duplicates, key=lambda e: e.get("date_start") or ""):
            lines.append(f"- {short(event)} — {(event.get('review_note') or '')[:120]}")
        lines.append("")
    section("Новые события в приложении", new_published, "без изменений")
    section("Изменились", changed, "изменений нет")
    section("Пропали из афиши (отмена или удаление)", gone_published, "всё на месте")
    if gone_drafts:
        section("Черновики исчезли из источников", gone_drafts, "—")

    # доступность сайта за последние сутки (данные tools/monitor.py)
    lines.append("## Доступность сайта")
    monitor_state = OUT / "monitor-state.json"
    if monitor_state.exists():
        try:
            state = json.loads(monitor_state.read_text(encoding="utf-8"))
            checks = state.get("checks") or []
            day_ago = (today - timedelta(days=1)).isoformat(timespec="seconds")
            recent = [c for c in checks if (c.get("ts") or "") >= day_ago]
            if recent:
                ok = sum(1 for c in recent if c.get("ok"))
                uptime = round(ok / len(recent) * 100, 1)
                avg_ms = round(sum(c.get("ms") or 0 for c in recent) / len(recent))
                lines.append(f"За сутки: **{uptime}%** · средний отклик {avg_ms} мс · проверок {len(recent)}")
            else:
                lines.append("_проверок за сутки не было_")
            if state.get("failing_since"):
                lines.append(f"Сейчас идёт сбой с {state['failing_since']}")
        except (ValueError, OSError):
            lines.append("_не удалось прочитать данные мониторинга_")
    else:
        lines.append("_мониторинг ещё не запускался_")
    lines.append("")

    report = OUT / f"digest-{today:%Y-%m-%d}.md"
    OUT.mkdir(parents=True, exist_ok=True)
    report.write_text("\n".join(lines), encoding="utf-8")

    if not args.no_save:
        SNAPSHOT.write_text(json.dumps({
            "generated_at": today.isoformat(timespec="seconds"),
            "published": {i: {"hash": v["hash"], "event": v["event"]} for i, v in now_pub.items()},
            "drafts": {i: {"hash": v["hash"], "event": v["event"]} for i, v in now_drafts.items()},
        }, ensure_ascii=False, indent=1), encoding="utf-8")

    print(f"Новых черновиков: {len(new_drafts)} | новых в афише: {len(new_published)} | "
          f"изменилось: {len(changed)} | пропало: {len(gone_published)}")
    print(f"Ждут проверки: {len(current['drafts'])} · опубликовано: {len(current['published'])}")
    print(f"Отчёт: {report}")
    if args.no_save:
        print("(снимок не обновлён — следующий запуск снова покажет те же изменения)")
    return 0


if __name__ == "__main__":
    sys.exit(main())
