#!/usr/bin/env python3
"""Готовит каталог app/ к публикации: копия + метка сборки + health.txt.

Запускается в GitHub Actions перед rsync:

    python tools/deploy/ci_stage.py --out build/app

Повторяет то, что делает tools/deploy/publish.py: подставляет __BUILD__
в sw.js и index.html и версионирует css/js, чтобы телефоны не брали старые
файлы из кэша.
"""

from __future__ import annotations

import argparse
import json
import shutil
from datetime import datetime, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
APP = ROOT / "app"

CSS_JS = ("css/app.css", "js/store.js", "js/map.js", "js/app.js", "data/data.js")
SW_ASSETS = ("./css/app.css", "./js/store.js", "./js/map.js", "./js/app.js", "./data/data.js")


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--out", default="build/app", help="куда сложить готовые файлы")
    ap.add_argument("--build-id", default="", help="метка сборки (по умолчанию — время UTC)")
    args = ap.parse_args()

    build_id = args.build_id or datetime.now(timezone.utc).strftime("%Y%m%d%H%M%S")
    out = Path(args.out)
    if out.exists():
        shutil.rmtree(out)
    shutil.copytree(APP, out)

    sw = out / "sw.js"
    data = sw.read_text(encoding="utf-8").replace("__BUILD__", build_id)
    for asset in SW_ASSETS:
        data = data.replace(f"{asset}'", f"{asset}?v={build_id}'")
    sw.write_text(data, encoding="utf-8")

    index = out / "index.html"
    data = index.read_text(encoding="utf-8").replace("__BUILD__", build_id)
    for asset in CSS_JS:
        data = data.replace(f'{asset}"', f'{asset}?v={build_id}"')
    index.write_text(data, encoding="utf-8")

    count = 0
    events = out / "data" / "events.json"
    if events.exists():
        count = json.loads(events.read_text(encoding="utf-8")).get("count", 0)
    stamp = datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M UTC")
    (out / "health.txt").write_text(
        f"ok\nupdated: {stamp}\nevents: {count}\nbuild: {build_id}\n",
        encoding="utf-8",
    )

    print(f"сборка {build_id}: событий {count} -> {out}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
