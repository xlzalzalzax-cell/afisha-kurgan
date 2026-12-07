#!/usr/bin/env python3
"""Подключение домена к серверу: проверка DNS, сертификат, nginx.

    $env:SSH_KEY="D:\\Tools\\keys\\afisha_vps"
    python tools/deploy/attach_domain.py --domain afisha-kurgan.ru --server 85.198.101.95

Запускать, когда A-запись домена уже указывает на сервер.
Скрипт идемпотентен: можно запускать повторно.
"""

from __future__ import annotations

import argparse
import os
import socket
import sys
import time
import urllib.request
from pathlib import Path

sys.path.insert(0, r"D:\Projects\afisha-kurgan\tools\bin\pylib")
import paramiko  # noqa: E402

KEY = os.environ.get("SSH_KEY", r"D:\Projects\afisha-kurgan\tools\bin\keys\afisha_vps")


def resolve(host: str) -> list[str]:
    try:
        return sorted({info[4][0] for info in socket.getaddrinfo(host, 80, socket.AF_INET)})
    except socket.gaierror:
        return []


def ssh(server: str, user: str = "root") -> paramiko.SSHClient:
    client = paramiko.SSHClient()
    client.set_missing_host_key_policy(paramiko.AutoAddPolicy())
    pkey = paramiko.RSAKey.from_private_key_file(KEY) if Path(KEY).exists() else None
    if pkey:
        client.connect(server, username=user, pkey=pkey, timeout=25, look_for_keys=False, allow_agent=False)
    else:
        client.connect(server, username=user, password=os.environ["SSH_PASS"], timeout=25,
                       look_for_keys=False, allow_agent=False)
    return client


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--domain", required=True)
    ap.add_argument("--server", required=True)
    ap.add_argument("--wait", type=int, default=0, help="сколько секунд ждать появления A-записи")
    args = ap.parse_args()

    deadline = time.time() + args.wait
    ips: list[str] = []
    while True:
        ips = resolve(args.domain)
        if args.server in ips or time.time() > deadline:
            break
        print(f"жду DNS… сейчас: {', '.join(ips) or 'нет записи'}")
        time.sleep(15)

    if not ips:
        print(f"✗ {args.domain} пока не разрешается в интернете — домен ещё не делегирован")
        print("  что проверить в Beget: A-запись @ → {0} и DNS-серверы ns1/ns2.beget.com".format(args.server))
        return 2
    if args.server not in ips:
        print(f"✗ {args.domain} указывает на {', '.join(ips)}, а сервер — {args.server}")
        print("  в Beget: Домены → DNS-записи → A @ → {0}".format(args.server))
        return 3

    print(f"✓ DNS в порядке: {args.domain} → {args.server}")

    client = ssh(args.server)
    try:
        commands = [
            (f'sed -i "s|server_name .*;|server_name {args.domain} www.{args.domain};|" '
             "/etc/nginx/sites-available/afisha && nginx -t", "правлю server_name"),
            ("systemctl reload nginx", "перезагружаю nginx"),
            (f"certbot --nginx -d {args.domain} -d www.{args.domain} --non-interactive --agree-tos "
             f"--register-unsafely-without-email --redirect 2>&1 | tail -5", "выпускаю сертификат"),
        ]
        for cmd, label in commands:
            print(f"— {label}")
            _, out, err = client.exec_command(cmd, timeout=300)
            text = (out.read() + err.read()).decode("utf-8", "replace").strip()
            print("  " + (text.replace("\n", "\n  ") if text else "ok"))
            if "nginx: configuration file" in text and "failed" in text:
                return 4
    finally:
        client.close()

    time.sleep(3)
    for url in (f"https://{args.domain}/health.txt", f"https://www.{args.domain}/health.txt"):
        try:
            with urllib.request.urlopen(url, timeout=25) as resp:
                body = resp.read().decode("utf-8", "replace").strip().replace("\n", " | ")
            print(f"✓ {url}: HTTP {resp.status} — {body}")
        except Exception as exc:  # noqa: BLE001
            print(f"✗ {url}: {type(exc).__name__} {str(exc)[:80]}")

    print(f"\nГотово: https://{args.domain}/")
    return 0


if __name__ == "__main__":
    sys.exit(main())
