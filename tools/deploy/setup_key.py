#!/usr/bin/env python3
"""Ставит наш SSH-ключ на сервер и проверяет вход по нему.

    $env:SSH_PASS="..."; python tools/deploy/setup_key.py --host 85.198.101.95
"""

from __future__ import annotations

import argparse
import os
import sys
from pathlib import Path

sys.path.insert(0, r"D:\Projects\afisha-kurgan\tools\bin\pylib")
import paramiko  # noqa: E402

KEY_DIR = Path(r"D:\Projects\afisha-kurgan\tools\bin\keys")
PRIV = KEY_DIR / "afisha_vps"
PUB = KEY_DIR / "afisha_vps.pub"


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--host", required=True)
    ap.add_argument("--user", default="root")
    args = ap.parse_args()

    password = os.environ.get("SSH_PASS", "")
    if not password:
        print("Не задан SSH_PASS")
        return 2

    pub = PUB.read_text(encoding="utf-8").strip()

    client = paramiko.SSHClient()
    client.set_missing_host_key_policy(paramiko.AutoAddPolicy())
    client.connect(args.host, username=args.user, password=password, timeout=25,
                   look_for_keys=False, allow_agent=False)
    try:
        cmd = (
            "mkdir -p ~/.ssh && chmod 700 ~/.ssh && touch ~/.ssh/authorized_keys && "
            "grep -qF '{key}' ~/.ssh/authorized_keys || echo '{key}' >> ~/.ssh/authorized_keys; "
            "chmod 600 ~/.ssh/authorized_keys; wc -l ~/.ssh/authorized_keys"
        ).format(key=pub)
        _, out, err = client.exec_command(cmd, timeout=60)
        print("authorized_keys:", out.read().decode().strip(), err.read().decode().strip())
    finally:
        client.close()

    # проверка входа по ключу
    pkey = paramiko.RSAKey.from_private_key_file(str(PRIV))
    check = paramiko.SSHClient()
    check.set_missing_host_key_policy(paramiko.AutoAddPolicy())
    check.connect(args.host, username=args.user, pkey=pkey, timeout=25,
                  look_for_keys=False, allow_agent=False)
    try:
        _, out, err = check.exec_command("echo key-auth-ok; whoami", timeout=30)
        result = out.read().decode().strip()
        print("проверка ключа:", result.replace("\n", " / "))
        return 0 if "key-auth-ok" in result else 1
    finally:
        check.close()


if __name__ == "__main__":
    sys.exit(main())
