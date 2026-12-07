#!/usr/bin/env python3
"""Аккуратно добавляет наш ключ в authorized_keys, сохраняя существующие."""
from __future__ import annotations

import os
import sys
from pathlib import Path

sys.path.insert(0, r"D:\Projects\afisha-kurgan\tools\bin\pylib")
import paramiko  # noqa: E402

HOST = sys.argv[1] if len(sys.argv) > 1 else "85.198.101.95"
KEY_DIR = Path(r"D:\Projects\afisha-kurgan\tools\bin\keys")
OURS = (KEY_DIR / "afisha_vps.pub").read_text(encoding="utf-8").strip()
OURS_B64 = OURS.split()[1][:40]

client = paramiko.SSHClient()
client.set_missing_host_key_policy(paramiko.AutoAddPolicy())
client.connect(HOST, username="root", password=os.environ["SSH_PASS"], timeout=25,
               look_for_keys=False, allow_agent=False)

sftp = client.open_sftp()
path = "/root/.ssh/authorized_keys"
try:
    current = sftp.open(path, "r").read().decode("utf-8", "replace")
except FileNotFoundError:
    current = ""

lines = [line.strip() for line in current.splitlines() if line.strip()]
print("строк было:", len(lines))
for line in lines:
    print("  ключ:", line.split()[1][:40] if len(line.split()) > 1 else line[:40], "|", line.split()[-1] if len(line.split()) > 2 else "")

if any(OURS_B64 in line for line in lines):
    print("наш ключ уже есть")
else:
    lines.append(OURS)
    payload = ("\n".join(lines) + "\n").encode("utf-8")
    sftp.open(path, "w").write(payload)
    sftp.chmod(path, 0o600)
    print("наш ключ добавлен, строк стало:", len(lines))

sftp.close()
client.close()

# проверка входа по ключу
pkey = paramiko.RSAKey.from_private_key_file(str(KEY_DIR / "afisha_vps"))
check = paramiko.SSHClient()
check.set_missing_host_key_policy(paramiko.AutoAddPolicy())
check.connect(HOST, username="root", pkey=pkey, timeout=25, look_for_keys=False, allow_agent=False)
try:
    _, out, _ = check.exec_command("echo key-auth-ok", timeout=20)
    print("проверка:", out.read().decode().strip())
finally:
    check.close()
