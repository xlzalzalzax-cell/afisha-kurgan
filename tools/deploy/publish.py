#!/usr/bin/env python3
"""Публикация app/ на VPS по SSH (paramiko): упаковать, залить, распаковать, проверить.

    $env:SSH_KEY = "D:\\Tools\\keys\\afisha_vps"
    python tools/deploy/publish.py --host 85.198.101.95 --domain 85.198.101.95.nip.io

Пароль (если нет ключа): переменная SSH_PASS.
"""

from __future__ import annotations

import argparse
import io
import os
import sys
import tarfile
import time
import urllib.request
from datetime import datetime
from pathlib import Path

sys.path.insert(0, r"D:\Projects\afisha-kurgan\tools\bin\pylib")
import paramiko  # noqa: E402

ROOT = Path(__file__).resolve().parent.parent.parent
APP = ROOT / "app"
REMOTE = "/var/www/afisha"


def connect(host: str, user: str) -> paramiko.SSHClient:
    client = paramiko.SSHClient()
    client.set_missing_host_key_policy(paramiko.AutoAddPolicy())
    key_path = os.environ.get("SSH_KEY", r"D:\Projects\afisha-kurgan\tools\bin\keys\afisha_vps")
    if key_path and Path(key_path).exists():
        pkey = paramiko.RSAKey.from_private_key_file(key_path)
        client.connect(host, username=user, pkey=pkey, timeout=25, look_for_keys=False, allow_agent=False)
    else:
        client.connect(host, username=user, password=os.environ["SSH_PASS"], timeout=25,
                       look_for_keys=False, allow_agent=False)
    return client


def build_archive(build_id: str, skip_media: bool = False) -> bytes:
    buffer = io.BytesIO()
    with tarfile.open(fileobj=buffer, mode="w:gz") as tar:
        for path in sorted(APP.rglob("*")):
            if not path.is_file():
                continue
            if skip_media and path.relative_to(APP).parts[0] == "media":
                continue
            data = path.read_bytes()
            # service worker получает метку сборки: установленное приложение увидит обновление
            if path.name == "sw.js":
                data = data.replace(b"__BUILD__", build_id.encode("ascii"))
                # тот же адрес с версией, что и в index.html: кэш офлайна совпадает
                for asset in (b"./css/app.css", b"./js/store.js", b"./js/map.js", b"./js/app.js", b"./data/data.js"):
                    data = data.replace(asset + b"'", asset + b"?v=" + build_id.encode("ascii") + b"'")
            # версия в адресах стилей и скриптов: телефон не сможет взять старый файл из кэша
            if path.name == "index.html":
                data = data.replace(b"__BUILD__", build_id.encode("ascii"))
                for asset in (b"css/app.css", b"js/store.js", b"js/map.js", b"js/app.js", b"data/data.js"):
                    data = data.replace(asset + b'"', asset + b"?v=" + build_id.encode("ascii") + b'"')
            info = tar.gettarinfo(str(path), arcname=str(path.relative_to(APP)))
            # размер в архиве должен совпадать с новым содержимым, иначе файл обрежется
            info.size = len(data)
            tar.addfile(info, io.BytesIO(data))
    return buffer.getvalue()


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--host", required=True)
    ap.add_argument("--domain", required=True)
    ap.add_argument("--user", default="root")
    ap.add_argument("--fast", action="store_true",
                    help="не загружать media/ — только код, шаблоны и данные")
    args = ap.parse_args()

    events_file = APP / "data" / "events.json"
    count = 0
    if events_file.exists():
        import json
        count = json.loads(events_file.read_text(encoding="utf-8")).get("count", 0)

    stamp = datetime.now().strftime("%Y-%m-%d %H:%M")
    (APP / "health.txt").write_text(f"ok\nupdated: {stamp}\nevents: {count}\n", encoding="utf-8")

    payload = build_archive(datetime.now().strftime("%Y%m%d%H%M%S"), skip_media=args.fast)
    print(f"архив: {len(payload) / 1024:.0f} КБ, событий: {count}" + (" (без media)" if args.fast else ""))

    client = connect(args.host, args.user)
    try:
        sftp = client.open_sftp()
        remote_tmp = "/tmp/afisha.tgz"
        with sftp.open(remote_tmp, "wb") as fh:
            fh.write(payload)
        sftp.close()
        print("архив загружен")

        excludes = "--exclude=uploads" + (" --exclude=media" if args.fast else "")
        command = (
            "set -e; "
            f"rm -rf {REMOTE}.new; mkdir -p {REMOTE}.new; "
            f"tar -xzf {remote_tmp} -C {REMOTE}.new; "
            f"mkdir -p {REMOTE}; rsync -a --delete --checksum {excludes} {REMOTE}.new/ {REMOTE}/; "
            f"rm -rf {REMOTE}.new {remote_tmp}; "
            f"chown -R www-data:www-data {REMOTE}; "
            "echo published"
        )
        _, stdout, stderr = client.exec_command(command, timeout=300)
        out = stdout.read().decode("utf-8", "replace").strip()
        err = stderr.read().decode("utf-8", "replace").strip()
        print("сервер:", out or err or "без ответа")
        if "published" not in out:
            return 1
    finally:
        client.close()

    time.sleep(2)
    url = f"https://{args.domain}/health.txt"
    try:
        with urllib.request.urlopen(url, timeout=25) as resp:
            body = resp.read().decode("utf-8", "replace")
        print(f"проверка {url}: HTTP {resp.status}")
        print("  " + body.replace("\n", " | ").strip())
    except Exception as exc:  # noqa: BLE001
        print(f"проверка не удалась: {type(exc).__name__} {str(exc)[:80]}")
        return 1

    print(f"\nГотово: https://{args.domain}/")
    return 0


if __name__ == "__main__":
    sys.exit(main())
