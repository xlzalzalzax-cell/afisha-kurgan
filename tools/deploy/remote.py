#!/usr/bin/env python3
"""Выполнение команд на сервере по SSH (пароль из переменной окружения SSH_PASS).

    set SSH_PASS=...    (Windows PowerShell: $env:SSH_PASS="...")
    python tools/deploy/remote.py --host 85.198.101.95 --user root --cmd "uname -a"
    python tools/deploy/remote.py --host ... --upload local:remote
"""

from __future__ import annotations

import argparse
import os
import sys
from pathlib import Path

sys.path.insert(0, r"D:\Projects\afisha-kurgan\tools\bin\pylib")  # paramiko стоит на D:

try:
    import paramiko
except ImportError:
    print("Нет paramiko: python -m pip install --target D:\\Tools\\pylib paramiko")
    raise SystemExit(2)


def connect(host: str, user: str, password: str, timeout: int = 20) -> paramiko.SSHClient:
    client = paramiko.SSHClient()
    client.set_missing_host_key_policy(paramiko.AutoAddPolicy())
    key_path = os.environ.get("SSH_KEY", "")
    if key_path and Path(key_path).exists():
        pkey = paramiko.RSAKey.from_private_key_file(key_path)
        client.connect(host, username=user, pkey=pkey, timeout=timeout,
                       look_for_keys=False, allow_agent=False)
    else:
        client.connect(host, username=user, password=password, timeout=timeout,
                       look_for_keys=False, allow_agent=False)
    return client


def run(client: paramiko.SSHClient, command: str) -> tuple[int, str, str]:
    stdin, stdout, stderr = client.exec_command(command, timeout=600)
    out = stdout.read().decode("utf-8", "replace")
    err = stderr.read().decode("utf-8", "replace")
    return stdout.channel.recv_exit_status(), out, err


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--host", required=True)
    ap.add_argument("--user", default="root")
    ap.add_argument("--cmd", default="")
    ap.add_argument("--upload", action="append", default=[], help="local:remote (можно несколько)")
    ap.add_argument("--timeout", type=int, default=20)
    args = ap.parse_args()

    password = os.environ.get("SSH_PASS", "")
    key_path = os.environ.get("SSH_KEY", "")
    if not password and not (key_path and Path(key_path).exists()):
        print("Не задан SSH_PASS (или SSH_KEY)")
        return 2

    client = connect(args.host, args.user, password, args.timeout)
    try:
        for pair in args.upload:
            local, remote = pair.rsplit(":", 1)
            sftp = client.open_sftp()
            sftp.put(str(Path(local)), remote)
            sftp.close()
            print(f"загружено: {local} -> {remote}")

        if args.cmd:
            code, out, err = run(client, args.cmd)
        else:
            env_cmd = os.environ.get("SSH_CMD", "").strip()
            if not env_cmd:
                return 0
            code, out, err = run(client, env_cmd)
        if True:
            if out:
                print(out, end="" if out.endswith("\n") else "\n")
            if err:
                print(err, file=sys.stderr, end="" if err.endswith("\n") else "\n")
            return code
    finally:
        client.close()


if __name__ == "__main__":
    sys.exit(main())
