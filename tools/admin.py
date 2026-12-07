#!/usr/bin/env python3
"""Админка афиши: черновики -> Excel/Google Sheets -> опубликованные события.

Правило MVP: парсер собирает всё, публикуется только проверенное руками.

    python tools/admin.py export        # drafts.json + events.json -> tools/out/admin.xlsx
    python tools/admin.py import        # admin.xlsx -> app/data/events.json (только status=published)
    python tools/admin.py publish-all   # демо/первичное наполнение: все черновики -> published
    python tools/admin.py stats
"""

from __future__ import annotations

import argparse
import json
import os
import sys
from datetime import datetime, timezone, timedelta
from pathlib import Path

from openpyxl import Workbook, load_workbook
from openpyxl.styles import Font, PatternFill, Alignment, Border, Side
from openpyxl.worksheet.datavalidation import DataValidation
from openpyxl.utils import get_column_letter

ROOT = Path(__file__).resolve().parent
PROJECT = ROOT.parent
# пути можно переопределить окружением — так админка и тесты работают на копии данных
APP_DATA = Path(os.environ.get("AFISHA_DATA_DIR") or PROJECT / "app" / "data")
OUT = Path(os.environ.get("AFISHA_OUT_DIR") or ROOT / "out")
TZ = timezone(timedelta(hours=5))

COLUMNS = [
    ("id", 22),
    ("status", 12),
    ("title", 42),
    ("genre", 14),
    ("date_start", 20),
    ("venue_id", 16),
    ("hall", 16),
    ("price_min", 10),
    ("price_max", 10),
    ("is_free", 9),
    ("age_limit", 9),
    ("ticket_url", 46),
    ("ticket_partner", 16),
    ("source", 12),
    ("source_url", 40),
    ("image_url", 40),
    ("announce", 46),
    ("tags", 24),
    ("updated_at", 20),
]
HEADER_FILL = PatternFill("solid", fgColor="1F2A44")
HEADER_FONT = Font(color="FFFFFF", bold=True, size=11)
DRAFT_FILL = PatternFill("solid", fgColor="FFF3CD")
THIN = Side(style="thin", color="D6DBE3")
BORDER = Border(left=THIN, right=THIN, top=THIN, bottom=THIN)


def load_json(path: Path, default):
    if not path.exists():
        return default
    return json.loads(path.read_text(encoding="utf-8"))


def drafts() -> list[dict]:
    """Рабочий список черновиков — его собирает tools/merge_drafts.py."""
    return load_json(OUT / "drafts.json", {"events": []})["events"]


def published() -> list[dict]:
    data = load_json(APP_DATA / "events.json", {"events": []})
    return data["events"]


def venues() -> list[dict]:
    return load_json(APP_DATA / "venues.json", {"venues": []})["venues"]


def event_key(e: dict) -> tuple:
    return (e.get("venue_id"), (e.get("title") or "").lower(), (e.get("date_start") or "")[:16])


def merge(drafts_list: list[dict], published_list: list[dict]) -> list[dict]:
    """Черновики вливаются в опубликованные по ключу; опубликованные не теряются.

    События, отклонённые в веб-админке (tools/out/rejected.json), не показываются
    в таблице, пока их не вернут в черновики.
    """
    rejected = {i for i in load_json(OUT / "rejected.json", {"ids": []})["ids"]}
    merged: dict[tuple, dict] = {event_key(e): e for e in published_list}

    def slot(event: dict) -> tuple:
        # площадка + минута начала: один и тот же сеанс у разных источников
        return (event.get("venue_id"), (event.get("date_start") or "")[:16])

    taken_slots = {slot(e) for e in published_list}

    for d in drafts_list:
        if d.get("id") in rejected:
            continue
        if d.get("source") in {"kassir", "quicktickets", "vk"} and slot(d) in taken_slots:
            continue  # официальный сайт площадки уже дал это событие
        key = event_key(d)
        taken_slots.add(slot(d))
        if key in merged:
            keep = merged[key]
            # не затираем ручные правки, но подтягиваем ссылку, если её раньше не было
            if not keep.get("ticket_url") and d.get("ticket_url"):
                keep["ticket_url"] = d["ticket_url"]
            continue
        merged[key] = {**d, "status": d.get("status", "draft")}
    return sorted(merged.values(), key=lambda e: e.get("date_start") or "")


def cmd_export(args) -> int:
    rows = merge(drafts(), published())
    OUT.mkdir(parents=True, exist_ok=True)
    path = OUT / (args.file or "admin.xlsx")

    wb = Workbook()
    ws = wb.active
    ws.title = "events"
    ws.append([c for c, _ in COLUMNS])
    for idx, (name, width) in enumerate(COLUMNS, start=1):
        ws.column_dimensions[get_column_letter(idx)].width = width
        cell = ws.cell(row=1, column=idx)
        cell.fill, cell.font = HEADER_FILL, HEADER_FONT
        cell.alignment = Alignment(vertical="center", wrap_text=True)
    ws.freeze_panes = "C2"
    ws.row_dimensions[1].height = 28

    for e in rows:
        ws.append([
            e.get("id"),
            e.get("status", "draft"),
            e.get("title"),
            e.get("genre"),
            e.get("date_start"),
            e.get("venue_id"),
            e.get("hall"),
            e.get("price_min"),
            e.get("price_max"),
            e.get("is_free"),
            e.get("age_limit"),
            e.get("ticket_url"),
            e.get("ticket_partner"),
            e.get("source"),
            e.get("source_url"),
            e.get("image_url"),
            e.get("announce"),
            ", ".join(e.get("tags") or []),
            e.get("updated_at"),
        ])
        row = ws.max_row
        for col in range(1, len(COLUMNS) + 1):
            ws.cell(row=row, column=col).border = BORDER
            ws.cell(row=row, column=col).alignment = Alignment(vertical="top", wrap_text=col in (3, 17))
        status_cell = ws.cell(row=row, column=2)
        if status_cell.value == "draft":
            for col in range(1, len(COLUMNS) + 1):
                ws.cell(row=row, column=col).fill = DRAFT_FILL

    last = max(ws.max_row, 2)
    dv = DataValidation(type="list", formula1='"draft,published,rejected"', allow_blank=False)
    dv.error = "Только draft, published или rejected"
    dv.errorTitle = "Недопустимый статус"
    ws.add_data_validation(dv)
    dv.add(f"B2:B{last + 200}")

    # второй лист — справка по площадкам, чтобы не искать id
    ws2 = wb.create_sheet("venues")
    ws2.append(["id", "name", "address", "lat", "lng", "site_url"])
    for c in range(1, 7):
        ws2.cell(row=1, column=c).fill = HEADER_FILL
        ws2.cell(row=1, column=c).font = HEADER_FONT
        ws2.column_dimensions[get_column_letter(c)].width = (16, 44, 30, 12, 12, 34)[c - 1]
    for v in venues():
        ws2.append([v["id"], v["name"], v["address"], v["lat"], v["lng"], v.get("site_url")])

    ws3 = wb.create_sheet("readme")
    ws3.column_dimensions["A"].width = 110
    for i, line in enumerate([
        "Как работать с таблицей",
        "",
        "1. Строки с жёлтой заливкой — свежие черновики парсера, их никто не проверял.",
        "2. Проверили событие — поставьте в колонке status: published.",
        "3. Событие отменилось или дубль — поставьте rejected (в приложение не попадёт).",
        "4. Правьте title, announce, price_*, ticket_url свободно: при импорте берётся таблица.",
        "5. Импорт: python tools/admin.py import --file tools/out/admin.xlsx",
        "6. После импорта пересоберите данные приложения: python tools/build_data.py",
        "",
        "Колонку id не меняйте: по ней событие сопоставляется при повторном парсинге.",
    ], start=1):
        ws3.cell(row=i, column=1, value=line)
    ws3.cell(row=1, column=1).font = Font(bold=True, size=13)

    wb.save(path)
    by_status: dict[str, int] = {}
    for e in rows:
        by_status[e.get("status", "draft")] = by_status.get(e.get("status", "draft"), 0) + 1
    print(f"Экспорт: {path} | строк: {len(rows)} | {by_status}")
    return 0


def cmd_import(args) -> int:
    path = Path(args.file or OUT / "admin.xlsx")
    if not path.is_absolute():
        path = (Path.cwd() / path).resolve()
    if not path.exists():
        print(f"Нет файла: {path}")
        return 2
    wb = load_workbook(path, data_only=True)
    ws = wb["events"]
    headers = [str(c.value).strip() if c.value else "" for c in ws[1]]
    index = {name: i for i, name in enumerate(headers)}
    missing = [n for n, _ in COLUMNS if n not in index and n != "tags"]
    if missing:
        print(f"В таблице нет колонок: {missing}")
        return 2

    now = datetime.now(TZ).isoformat(timespec="seconds")
    events, rejected = [], 0
    for row in ws.iter_rows(min_row=2, values_only=True):
        if not row or not row[index["title"]]:
            continue
        rec = {name: row[index[name]] if name in index else None for name, _ in COLUMNS}
        rec["is_free"] = str(rec.get("is_free")).strip().lower() in {"true", "1", "да", "yes"}
        for num in ("price_min", "price_max"):
            try:
                rec[num] = int(rec[num]) if rec[num] not in (None, "") else None
            except (TypeError, ValueError):
                rec[num] = None
        raw_tags = rec.pop("tags", None) or ""
        rec["tags"] = [t.strip() for t in str(raw_tags).split(",") if t.strip()]
        rec["status"] = str(rec.get("status") or "draft").strip().lower()
        if rec["status"] == "rejected":
            rejected += 1
            continue
        if rec["status"] != "published":
            continue
        rec["id"] = str(rec.get("id") or "").strip() or f"ev-manual-{abs(hash(rec['title'])) % 100000}"
        rec["date_start"] = str(rec["date_start"]).replace(" ", "T") if rec["date_start"] else None
        rec["updated_at"] = now
        events.append(rec)

    events.sort(key=lambda e: e.get("date_start") or "")
    payload = {
        "generated_at": now,
        "city": "Курган",
        "count": len(events),
        "events": events,
    }
    (APP_DATA / "events.json").write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")
    print(f"Импорт: {path} | опубликовано: {len(events)} | отклонено: {rejected}")
    print(f"Записано: {APP_DATA / 'events.json'}")
    return 0


def cmd_publish_all(args) -> int:
    """Первичное наполнение или демо: берём все черновики и публикуем скопом.

    Без --force уже опубликованные записи сохраняются (ручные правки не теряются),
    с --force база пересобирается из черновиков начисто.
    """
    rows = merge(drafts(), [] if args.force else published())
    now = datetime.now(TZ).isoformat(timespec="seconds")
    for e in rows:
        e["status"] = "published"
        e["updated_at"] = now
    payload = {"generated_at": now, "city": "Курган", "count": len(rows), "events": rows}
    (APP_DATA / "events.json").write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")
    print(f"Опубликовано всего: {len(rows)} -> {APP_DATA / 'events.json'}{' (force)' if args.force else ''}")
    return 0


def cmd_stats(args) -> int:
    pub, dr = published(), drafts()
    print(f"Опубликовано: {len(pub)} | черновиков: {len(dr)} | площадок: {len(venues())}")
    by_venue: dict[str, int] = {}
    for e in pub:
        by_venue[e["venue_id"]] = by_venue.get(e["venue_id"], 0) + 1
    for vid, n in sorted(by_venue.items()):
        print(f"  {vid}: {n}")
    free = [e for e in pub if e.get("is_free")]
    print(f"  бесплатных: {len(free)}")
    no_link = [e for e in pub if not e.get("ticket_url")]
    print(f"  без ссылки на покупку: {len(no_link)}")
    return 0


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("command", choices=["export", "import", "publish-all", "stats"])
    ap.add_argument("--file")
    ap.add_argument("--force", action="store_true", help="publish-all: пересобрать из черновиков начисто")
    args = ap.parse_args()
    return {
        "export": cmd_export,
        "import": cmd_import,
        "publish-all": cmd_publish_all,
        "stats": cmd_stats,
    }[args.command](args)


if __name__ == "__main__":
    sys.exit(main())
