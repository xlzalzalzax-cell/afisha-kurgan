#!/usr/bin/env python3
"""Ежедневное обновление концертных событий (Kassir, QuickTickets, филармония/драма).

Что делает:
  * собирает свежие данные парсеров на 12 месяцев вперёд;
  * обновляет уже опубликованные события по тем же id;
  * новые события добавляет на сайт;
  * отменённые в VK посты помечает удалёнными;
  * если событие исчезло из источника — оставляет его на сайте и создаёт
    черновик-проверку для администратора;
  * прошедшие события убирает в корзину.

Запуск:
    python tools/concerts_refresh.py --collect
    python tools/concerts_refresh.py --no-collect --dry-run
"""

from __future__ import annotations

import argparse
import json
import os
import re
import shutil
import subprocess
import sys
import time
import urllib.request
from datetime import date, datetime, timedelta, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parent
OUT = ROOT / "out"
TZ = timezone(timedelta(hours=5))
CREDENTIALS = ROOT / "bin" / "admin_import.json"
JOURNAL = OUT / "concerts-refresh.log"
SOURCE_SETS = {
    "kassir": {"kassir"},
    "quicktickets": {"quicktickets"},
    "afisha": {"filarmonia", "drama"},
}
MONTHS = ["январь", "февраль", "март", "апрель", "май", "июнь", "июль", "август", "сентябрь", "октябрь", "ноябрь", "декабрь"]
CANCEL_RE = re.compile(r"(?<!не )\bотмен(?:ен|ена|ено|ены|яется|яют|или)\b|отмен[её]н", re.IGNORECASE)


def log(line: str) -> None:
    stamp = datetime.now(TZ).isoformat(timespec="seconds")
    text = f"{stamp} {line}"
    print(text, flush=True)
    JOURNAL.parent.mkdir(parents=True, exist_ok=True)
    with JOURNAL.open("a", encoding="utf-8") as fh:
        fh.write(text + "\n")


def request_json(url: str, token: str | None = None, payload: dict | None = None, method: str | None = None) -> dict:
    data = json.dumps(payload, ensure_ascii=False).encode("utf-8") if payload is not None else None
    headers = {"Content-Type": "application/json"} if data is not None else {}
    if token:
        headers["X-Admin-Token"] = token
    req = urllib.request.Request(url, data=data, headers=headers, method=method)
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


def collect() -> tuple[list[dict], dict[str, bool]]:
    py = sys.executable
    node = os.environ.get("NODE") or shutil.which("node") or "node"
    if not Path(node).exists() and shutil.which(node) is None:
        node = r"C:\Users\Spyro\.dsh\dsh-runtimes\dsh-primary-runtime\dependencies\node\bin\node.exe"
    fresh: list[dict] = []
    ok = {k: False for k in SOURCE_SETS}

    # Kassir
    try:
        rc = subprocess.run([py, "-X", "utf8", str(ROOT / "parse_kassir.py")], cwd=ROOT, timeout=240).returncode
        path = OUT / "drafts-kassir.json"
        if rc == 0 and path.exists():
            data = json.loads(path.read_text(encoding="utf-8"))
            items = data.get("events") or []
            if items:
                fresh.extend(items)
                ok["kassir"] = True
            log(f"kassir: {len(items)}")
    except Exception as exc:
        log(f"kassir: ошибка {type(exc).__name__}: {exc}")

    # QuickTickets
    try:
        rc = subprocess.run([node, str(ROOT / "parse_qt.mjs")], cwd=ROOT, timeout=360).returncode
        path = OUT / "drafts-qt.json"
        if rc == 0 and path.exists():
            data = json.loads(path.read_text(encoding="utf-8"))
            items = data.get("events") or []
            if items:
                fresh.extend(items)
                ok["quicktickets"] = True
            log(f"quicktickets: {len(items)}")
    except Exception as exc:
        log(f"quicktickets: ошибка {type(exc).__name__}: {exc}")

    # Филармония и театр драмы — по месяцам, 12 месяцев вперёд
    today = datetime.now(TZ).date()
    month_names = [MONTHS[(today.month - 1 + i) % 12] for i in range(12)]
    agg: dict[str, dict] = {}
    all_ok = True
    for month in month_names:
        try:
            rc = subprocess.run([py, "-X", "utf8", str(ROOT / "parse_afisha.py"), "--month", month],
                                cwd=ROOT, timeout=120).returncode
            path = OUT / "drafts-ktko.json"
            if rc != 0 or not path.exists():
                all_ok = False
                continue
            data = json.loads(path.read_text(encoding="utf-8"))
            for item in data.get("events") or []:
                if item.get("id"):
                    agg[item["id"]] = item
        except Exception as exc:
            all_ok = False
            log(f"afisha {month}: {type(exc).__name__}: {exc}")
    if agg and all_ok:
        fresh.extend(agg.values())
        ok["afisha"] = True
    (OUT / "drafts-ktko-year.json").write_text(json.dumps({"events": list(agg.values())}, ensure_ascii=False, indent=1), encoding="utf-8")
    log(f"afisha: {len(agg)}")
    return fresh, ok


def load_fresh() -> list[dict]:
    fresh: dict[str, dict] = {}
    for name in ("drafts-kassir.json", "drafts-qt.json", "drafts-ktko-year.json", "drafts-ktko.json"):
        path = OUT / name
        if not path.exists():
            continue
        try:
            data = json.loads(path.read_text(encoding="utf-8"))
        except Exception:
            continue
        for item in data.get("events") or []:
            eid = item.get("id")
            if eid:
                fresh[eid] = item
    return list(fresh.values())


AFISHA_FIELDS = ("title", "date_start", "date_end", "venue_id", "hall", "price_min", "price_max",
                 "is_free", "age_limit", "description", "image_url", "ticket_url", "ticket_partner",
                 "source_url", "source", "tags", "genre", "announce")


def normalize_url(url: str) -> str:
    return (url or "").replace("https://vk.ru/", "https://vk.com/").rstrip("/")


def write_audit(published: list[dict], fresh_by_id: dict[str, dict],
                fresh_ids_by_source: dict[str, set]) -> dict:
    """Контрольный проход: дубли, пропавшие события и подозрительные серии."""
    from collections import defaultdict

    parser_sources = set().union(*SOURCE_SETS.values())
    titles: dict[tuple[str, str], list[str]] = defaultdict(list)
    same_slot: dict[tuple[str, str, str], list[str]] = defaultdict(list)
    missing: list[dict] = []
    for event in published:
        source = event.get("source")
        if source not in parser_sources:
            continue
        eid = event.get("id")
        key = (event.get("venue_id") or "", (event.get("title") or "").strip().lower())
        titles[key].append(str(event.get("date_start") or "")[:10])
        same_slot[(event.get("venue_id") or "", (event.get("title") or "").strip().lower(),
                   str(event.get("date_start") or "")[:16])].append(eid)
        group = next((g for g, sources in SOURCE_SETS.items() if source in sources), None)
        if group and eid and eid not in fresh_ids_by_source.get(group, set()):
            missing.append({"id": eid, "title": event.get("title"), "source": source,
                            "date": event.get("date_start")})

    long_series = []
    for (venue, title), dates in titles.items():
        dates = sorted(d for d in dates if d)
        if len(dates) >= 8 and dates and (date.fromisoformat(dates[-1]) - date.fromisoformat(dates[0])).days >= 10:
            long_series.append({"venue_id": venue, "title": title, "count": len(dates),
                                "first": dates[0], "last": dates[-1]})
    duplicates = [{"venue_id": k[0], "title": k[1], "date": k[2], "ids": ids}
                  for k, ids in same_slot.items() if len(ids) > 1]
    report = {
        "generated_at": datetime.now(TZ).isoformat(timespec="seconds"),
        "published": len(published),
        "missing_from_source": missing,
        "long_series": long_series,
        "exact_duplicates": duplicates,
    }
    OUT.mkdir(parents=True, exist_ok=True)
    (OUT / "events-audit.json").write_text(json.dumps(report, ensure_ascii=False, indent=1), encoding="utf-8")
    log(f"аудит: пропавших из источника {len(missing)}, дублей {len(duplicates)}, длинных серий {len(long_series)}")
    return report


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--collect", action="store_true", help="сначала запустить парсеры")
    ap.add_argument("--no-collect", action="store_true")
    ap.add_argument("--dry-run", action="store_true")
    ap.add_argument("--url", default="https://afisha-kurgan.ru")
    args = ap.parse_args()

    fresh: list[dict] = []
    ok = {k: False for k in SOURCE_SETS}
    if args.collect and not args.no_collect:
        fresh, ok = collect()
    else:
        fresh = load_fresh()
        ok = {k: True for k in SOURCE_SETS}
    if not any(ok.values()):
        log("нет успешных источников — пропускаю")
        return 1
    today = datetime.now(TZ).date().isoformat()
    max_day = (datetime.now(TZ).date() + timedelta(days=365)).isoformat()
    fresh = [e for e in fresh
             if ((e.get("date_end") or e.get("date_start") or "")[:10] or "") >= today
             and ((e.get("date_start") or "")[:10] or "") <= max_day]
    log(f"свежих событий: {len(fresh)}; источники: {', '.join(k for k, v in ok.items() if v)}")

    base = args.url.rstrip("/")
    login, password = credentials()
    if not login or not password:
        log("нет логина/пароля админки")
        return 2
    tok = request_json(base + "/admin/api/login", payload={"login": login, "password": password})["token"]
    state = request_json(base + "/admin/api/state", token=tok)
    published = state.get("published") or []
    drafts = state.get("drafts") or []
    published_by_id = {e.get("id"): e for e in published}
    fresh_by_id = {e.get("id"): e for e in fresh if e.get("id")}
    today = datetime.now(TZ).date().isoformat()

    # 1. Убираем прошедшие события.
    for event in list(published):
        end = (event.get("date_end") or event.get("date_start") or "")[:10]
        if not end or end < today:
            if not args.dry_run:
                try:
                    request_json(base + "/admin/api/status", token=tok,
                                 payload={"id": event["id"], "status": "rejected", "reason": "срок прошёл"})
                except Exception as exc:
                    log(f"не удалось убрать прошедшее {event['id']}: {exc}")
            published_by_id.pop(event.get("id"), None)
            log(f"прошедшее: {event.get('id')}")

    # 2. Отменённые посты ВК.
    vk_posts = {}
    for f in (OUT / "vk").glob("*.json"):
        if f.name in ("inbox.json", "ocr-cache.json") or f.name.endswith("_deep.json"):
            continue
        try:
            data = json.loads(f.read_text(encoding="utf-8"))
        except Exception:
            continue
        for post in data.get("posts") or []:
            if post.get("url"):
                vk_posts[normalize_url(post["url"])] = (post.get("text") or "") + "\n" + (post.get("ocr_text") or "")
    for event in list(published_by_id.values()):
        if event.get("source") != "vk":
            continue
        text = vk_posts.get(normalize_url(event.get("source_url") or ""), "")
        if text and CANCEL_RE.search(text):
            if not args.dry_run:
                try:
                    request_json(base + "/admin/api/status", token=tok,
                                 payload={"id": event["id"], "status": "rejected", "reason": "отменено в ВК"})
                except Exception as exc:
                    log(f"не удалось убрать отменённое {event['id']}: {exc}")
            published_by_id.pop(event["id"], None)
            log(f"отменено в ВК: {event['id']}")

    # 3. Свежие события: обновляем существующие, новые добавляем.
    fresh_ids_by_source: dict[str, set] = {k: set() for k in SOURCE_SETS}
    for src_name, item in fresh_by_id.items():
        src = item.get("source")
        for group, sources in SOURCE_SETS.items():
            if src in sources:
                fresh_ids_by_source[group].add(src_name)
        old = published_by_id.get(src_name)
        if old:
            fields = {}
            for key in AFISHA_FIELDS:
                if key not in item:
                    continue
                new = item.get(key)
                oldv = old.get(key)
                # Название, описание и постер уже могут быть отредактированы
                # человеком — не перетираем их данными парсера.
                if key == "title" and oldv:
                    continue
                if key in ("description", "announce") and oldv:
                    continue
                if key == "image_url" and oldv:
                    continue
                if new in (None, "") and oldv not in (None, ""):
                    continue
                if key == "tags":
                    new = new or []
                if new != oldv:
                    fields[key] = new
            if fields:
                if not args.dry_run:
                    try:
                        request_json(base + "/admin/api/update", token=tok,
                                     payload={"id": src_name, "fields": fields})
                    except Exception as exc:
                        log(f"не удалось обновить {src_name}: {exc}")
                        continue
                log(f"обновлено: {src_name} ({', '.join(fields)})")
        else:
            # новое событие — добавляем и публикуем;
            # если площадка неизвестна, import вернёт его в skipped.
            if not args.dry_run:
                try:
                    req = request_json(base + "/admin/api/drafts/import", token=tok,
                                       payload={"source": item.get("source") or "concert", "events": [item]})
                    accepted = req.get("accepted", 0)
                    if accepted:
                        request_json(base + "/admin/api/status", token=tok,
                                     payload={"id": src_name, "status": "published",
                                              "reason": "новое событие из источника"})
                        published_by_id[src_name] = item
                        log(f"новое: {src_name} | {item.get('title')} | {item.get('date_start','')[:16]}")
                    else:
                        log(f"новое пропущено: {src_name} | {req.get('skipped')}")
                except Exception as exc:
                    log(f"не удалось добавить новое {src_name}: {exc}")

    # 4. Исчезнувшие события: оставляем и создаём проверку администратора.
    draft_ids = {d.get("id") for d in drafts}
    for event in list(published_by_id.values()):
        src = event.get("source")
        group = next((g for g, sources in SOURCE_SETS.items() if src in sources), None)
        if not group or not ok.get(group):
            continue
        eid = event.get("id")
        if eid in fresh_ids_by_source[group] or not eid:
            continue
        review_id = "review-" + eid
        if review_id in draft_ids:
            continue
        review = dict(event)
        review["id"] = review_id
        review["status"] = "draft"
        review["source"] = "review"
        review["review_reason"] = "исчезло из источника"
        review["review_note"] = f"Событие «{event.get('title', '')}» больше не найдено в источнике {group}. Запись оставлена на сайте; проверьте актуальность."
        review["source_event_id"] = eid
        if not args.dry_run:
            try:
                request_json(base + "/admin/api/drafts/import", token=tok,
                             payload={"source": "review", "events": [review]})
                draft_ids.add(review_id)
            except Exception as exc:
                log(f"не удалось создать проверку {eid}: {exc}")
        log(f"на проверку: {eid} | {event.get('title')}")

    write_audit(list(published_by_id.values()), fresh_by_id, fresh_ids_by_source)
    log("готово")
    return 0


if __name__ == "__main__":
    sys.exit(main())
