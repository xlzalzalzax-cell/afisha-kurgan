#!/usr/bin/env python3
"""Сверяет ключ на сервере с локальным и показывает причину отказа."""
from __future__ import annotations

import os
import sys
from pathlib import Path

sys.path.insert(0, r"D:\Projects\afisha-kurgan\tools\bin\pylib")
import paramiko  # noqa: E402

HOST = "85.198.101.95"
KEY_DIR = Path(r"D:\Projects\afisha-kurgan\tools\bin\keys")
local_pub = (KEY_DIR / "afisha_vps.pub").read_text(encoding="utf-8").strip()

client = paramiko.SSHClient()
client.set_missing_host_key_policy(paramiko.AutoAddPolicy())
client.connect(HOST, username="root", password=os.environ["SSH_PASS"], timeout=25,
               look_for_keys=False, allow_agent=False)

sftp = client.open_sftp()
remote = sftp.open("/root/.ssh/authorized_keys", "r").read().decode("utf-8", "replace").strip()

print("локальный ключ: длина", len(local_pub), "| тип", local_pub.split()[0], "| base64", len(local_pub.split()[1]))
print("на сервере:     длина", len(remote), "| тип", remote.split()[0] if remote else "-", "| base64", len(remote.split()[1]) if remote else 0)
print("совпадает:", local_pub.split()[1] == (remote.split()[1] if remote else ""))

# перезаписываем ровно нашим ключом
sftp.open("/root/.ssh/authorized_keys", "w").write((local_pub + "\n").encode("utf-8"))
sftp.chmod("/root/.ssh/authorized_keys", 0o600)
print("файл перезаписан нашим ключом")

# что говорит sshd про отказ
_, out, _ = client.exec_command(
    "grep -Ei 'authentication|authorized|invalid|refused|key' /var/log/auth.log 2>/dev/null | tail -8", timeout=30)
print("\nлог sshd:")
print(out.read().decode("utf-8", "replace").strip() or "(пусто)")

sftp.close()
client.close()

pkey = paramiko.RSAKey.from_private_key_file(str(KEY_DIR / "afisha_vps"))
print("\nотпечаток локального ключа:", pkey.get_fingerprint().hex())
try:
    check = paramiko.SSHClient()
    check.set_missing_host_key_policy(paramiko.AutoAddPolicy())
    check.connect(HOST, username="root", pkey=pkey, timeout=25, look_for_keys=False, allow_agent=False)
    _, out, _ = check.exec_command("echo key-auth-ok", timeout=20)
    print("вход по ключу:", out.read().decode().strip())
    check.close()
except Exception as exc:  # noqa: BLE001
    print("вход по ключу не удался:", type(exc).__name__, str(exc)[:80])
