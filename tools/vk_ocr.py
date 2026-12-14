#!/usr/bin/env python3
"""OCR картинок из собранных постов ВК (Windows OCR, бесплатно).

    python tools/vk_ocr.py --only kodnt45
    python tools/vk_ocr.py                 # все источники из tools/out/vk/

Результат дописывается в tools/out/vk/<id>.json как поле ocr_text у поста.
Кэш: tools/out/vk/ocr-cache.json — одна и та же картинка не распознаётся дважды.
"""

from __future__ import annotations

import argparse
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parent
VK_DIR = ROOT / "out" / "vk"
CACHE_PATH = VK_DIR / "ocr-cache.json"
OCR_SCRIPT = ROOT / "ocr_image.ps1"


def load_cache() -> dict:
    if CACHE_PATH.exists():
        try:
            return json.loads(CACHE_PATH.read_text(encoding="utf-8"))
        except Exception:
            return {}
    return {}


def save_cache(cache: dict) -> None:
    CACHE_PATH.write_text(json.dumps(cache, ensure_ascii=False, indent=1), encoding="utf-8")


def recognize(image_url: str, cache: dict) -> str:
    if image_url in cache:
        return cache[image_url]
    if not image_url or not re.match(r"^https?://", image_url):
        return ""
    tmp = Path(tempfile.gettempdir()) / "afisha-ocr-image.jpg"
    try:
        req = urllib.request.Request(image_url, headers={"User-Agent": "Mozilla/5.0"})
        with urllib.request.urlopen(req, timeout=10) as resp:
            tmp.write_bytes(resp.read())
        if os.name == "nt":
            result = subprocess.run(
                ["powershell.exe", "-NoProfile", "-ExecutionPolicy", "Bypass", "-File", str(OCR_SCRIPT),
                 "-ImagePath", str(tmp)],
                capture_output=True, text=True, timeout=60, encoding="utf-8", errors="replace",
            )
        else:
            result = subprocess.run(
                ["tesseract", str(tmp), "stdout", "-l", "rus+eng", "--psm", "6"],
                capture_output=True, text=True, timeout=60, encoding="utf-8", errors="replace",
            )
        text = " ".join((result.stdout or "").split())
    except Exception:
        text = ""
    cache[image_url] = text[:4000]
    try:
        tmp.unlink()
    except OSError:
        pass
    return cache[image_url]


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--only", default="")
    ap.add_argument("--max-images", type=int, default=2)
    ap.add_argument("--no-ocr", action="store_true")
    ap.add_argument("--only-undated", action="store_true")
    args = ap.parse_args()

    if os.name == "nt" and not OCR_SCRIPT.exists():
        print(f"нет OCR-скрипта: {OCR_SCRIPT}")
        return 1
    if os.name != "nt" and not shutil.which("tesseract"):
        print("нет tesseract: установите tesseract-ocr и tesseract-ocr-rus")
        return 1
    cache = load_cache()
    date_like = re.compile(r"(январ|феврал|март|апрел|мая|июн|июл|август|сентябр|октябр|ноябр|декабр|\\b\\d{1,2}[./]\\d{1,2}\\b|сегодня|завтра|послезавтра|весь\\s+\\w+)", re.IGNORECASE)
    files = sorted(VK_DIR.glob("*.json"))
    total_posts = total_images = 0
    for path in files:
        if path.name in ("inbox.json", "ocr-cache.json") or path.name.endswith("_deep.json"):
            continue
        if args.only and path.stem != args.only:
            continue
        try:
            data = json.loads(path.read_text(encoding="utf-8"))
        except Exception:
            continue
        posts = data.get("posts") or []
        changed = False
        for post in posts:
            if args.only_undated and date_like.search(post.get("text") or ""):
                continue
            images = post.get("images") or ([post.get("image")] if post.get("image") else [])
            images = [u for u in images if u][:args.max_images]
            if not images:
                continue
            if args.no_ocr:
                continue
            texts = []
            for url in images:
                text = recognize(url, cache)
                if text:
                    texts.append(text)
                total_images += 1
            if texts:
                post["ocr_text"] = " ".join(texts)[:4000]
                changed = True
            total_posts += 1
        if changed:
            path.write_text(json.dumps(data, ensure_ascii=False, indent=1), encoding="utf-8")
            save_cache(cache)
        print(f"{path.stem}: постов с картинками {sum(1 for p in posts if p.get('ocr_text'))}", flush=True)
    save_cache(cache)
    print(f"обработано постов: {total_posts}, картинок: {total_images}, кэш: {len(cache)}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
