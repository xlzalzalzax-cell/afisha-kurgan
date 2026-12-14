#!/usr/bin/env python3
"""PDF-отчёт площадке: красивая карточка с цифрами за период.

    python tools/venue_report_pdf.py --token <админский токен> --venue ven-filarmonia
    python tools/venue_report_pdf.py --token ... --all

Собирает HTML и печатает его в PDF через headless Chrome (без сторонних библиотек).
Файлы: tools/out/reports/<площадка>-<дата>.pdf
"""

from __future__ import annotations

import argparse
import json
import os
import subprocess
import sys
import urllib.request
from collections import defaultdict
from datetime import datetime
from pathlib import Path

ROOT = Path(__file__).resolve().parent
OUT = ROOT / "out" / "reports"
CHROME = os.environ.get("CHROME_PATH", r"C:\Program Files\Google\Chrome\Application\chrome.exe")


def fetch(url: str, token: str) -> dict:
    req = urllib.request.Request(f"{url.rstrip('/')}/api/stats", headers={"X-Admin-Token": token})
    with urllib.request.urlopen(req, timeout=25) as resp:
        return json.loads(resp.read().decode("utf-8"))


def html_for(venue_id: str, rows: list[dict], venue_names: dict[str, str]) -> str:
    views = sum(r.get("views", 0) for r in rows)
    clicks = sum(r.get("clicks", 0) for r in rows)
    ctr = f"{clicks / views * 100:.0f}%" if views else "—"
    top = sorted(rows, key=lambda r: (-r.get("clicks", 0), -r.get("views", 0)))[:6]
    name = venue_names.get(venue_id, venue_id)
    today = datetime.now().strftime("%d.%m.%Y")

    items = "\n".join(
        f"<tr><td>{r.get('title', '')}</td><td>{(r.get('date_start') or '')[:16].replace('T', ' ')}</td>"
        f"<td class=n>{r.get('views', 0)}</td><td class=n>{r.get('clicks', 0)}</td></tr>"
        for r in top
    ) or "<tr><td colspan=4 class=empty>Пока нет данных</td></tr>"

    return f"""<!DOCTYPE html>
<html lang="ru"><head><meta charset="utf-8"><style>
  @page {{ size: A4; margin: 18mm; }}
  body {{ font-family: -apple-system, "Segoe UI", Roboto, sans-serif; color: #171a26; }}
  .brand {{ color: #3f4bc8; font-weight: 700; letter-spacing: .08em; font-size: 11px; text-transform: uppercase; }}
  h1 {{ font-size: 26px; margin: 6px 0 2px; }}
  .sub {{ color: #6f7488; font-size: 13px; margin-bottom: 22px; }}
  .cards {{ display: flex; gap: 12px; margin-bottom: 24px; }}
  .card {{ flex: 1; border: 1px solid #e6e2da; border-radius: 14px; padding: 14px 16px; background: #f7f5f0; }}
  .card b {{ display: block; font-size: 26px; margin-top: 4px; }}
  .card span {{ font-size: 11px; color: #6f7488; text-transform: uppercase; letter-spacing: .06em; }}
  table {{ width: 100%; border-collapse: collapse; font-size: 12.5px; }}
  th {{ text-align: left; font-size: 10px; text-transform: uppercase; letter-spacing: .06em; color: #6f7488; padding: 8px 6px; border-bottom: 1px solid #e6e2da; }}
  td {{ padding: 8px 6px; border-bottom: 1px solid #f0ede6; }}
  td.n {{ text-align: right; font-variant-numeric: tabular-nums; }}
  td.empty {{ color: #6f7488; }}
  .foot {{ margin-top: 26px; font-size: 11px; color: #6f7488; }}
</style></head><body>
  <div class="brand">Афиша · Курган</div>
  <h1>{name}</h1>
  <div class="sub">Отчёт за неделю · сформирован {today}</div>
  <div class="cards">
    <div class="card"><span>Просмотры</span><b>{views}</b></div>
    <div class="card"><span>Переходы «Купить»</span><b>{clicks}</b></div>
    <div class="card"><span>Конверсия</span><b>{ctr}</b></div>
  </div>
  <table>
    <thead><tr><th>Событие</th><th>Когда</th><th>Смотрели</th><th>Купить</th></tr></thead>
    <tbody>{items}</tbody>
  </table>
  <div class="foot">Данные собираются без cookies и персональных данных: только просмотры карточек и переходы на покупку.</div>
</body></html>"""


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--url", default="https://85.198.101.95.nip.io")
    ap.add_argument("--token", required=True)
    ap.add_argument("--venue", action="append", default=[])
    ap.add_argument("--all", action="store_true")
    args = ap.parse_args()

    data = fetch(args.url, args.token.strip().lstrip("\ufeff"))
    by_venue: dict[str, list[dict]] = defaultdict(list)
    for row in data.get("events") or []:
        by_venue[row.get("venue_id") or "—"].append(row)

    venues = list(by_venue) if args.all else (args.venue or list(by_venue))
    if not venues:
        print("Нет данных для отчёта.")
        return 1

    # имена площадок из локального venues.json, если есть
    names: dict[str, str] = {}
    import os
    venues_file = Path(os.environ.get("AFISHA_DATA_DIR") or (ROOT.parent / "app" / "data")) / "venues.json"
    if not venues_file.exists():
        venues_file = Path("/var/www/afisha/data/venues.json")
    if venues_file.exists():
        try:
            for v in json.loads(venues_file.read_text(encoding="utf-8")).get("venues") or []:
                names[v["id"]] = v.get("short_name") or v.get("name") or v["id"]
        except (json.JSONDecodeError, OSError):
            pass

    OUT.mkdir(parents=True, exist_ok=True)
    made = 0
    for venue_id in venues:
        html = html_for(venue_id, by_venue.get(venue_id, []), names)
        stamp = datetime.now().strftime("%Y-%m-%d")
        html_file = OUT / f"{venue_id}-{stamp}.html"
        pdf_file = OUT / f"{venue_id}-{stamp}.pdf"
        html_file.write_text(html, encoding="utf-8")
        try:
            node = os.environ.get("DSH_NODE_EXECUTABLE", "node")
            subprocess.run(
                [node, str(ROOT / "print_pdf.mjs"), str(html_file), str(pdf_file)],
                check=True, timeout=120, capture_output=True,
            )
            if pdf_file.exists() and pdf_file.stat().st_size > 1000:
                print(f"готово: {pdf_file} ({pdf_file.stat().st_size // 1024} КБ)")
                made += 1
            else:
                print(f"PDF пустой: {pdf_file}")
        except Exception as exc:  # noqa: BLE001
            print(f"не удалось напечатать {venue_id}: {type(exc).__name__} {exc}")

    print(f"\nОтчётов сделано: {made}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
