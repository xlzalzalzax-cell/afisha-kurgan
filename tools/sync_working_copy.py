"""Перенос рабочей копии афиши между компьютером и VPS.

    python tools/sync_working_copy.py pull
    python tools/sync_working_copy.py push

pull — забрать с сервера публичные данные, черновики, источники и загрузки.
push — отправить локальные данные и состояние админки обратно, не трогая код и media.
"""

from __future__ import annotations

import argparse
import os
import shutil
import sys
from datetime import datetime
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
TOOLS = ROOT / "tools"
sys.path.insert(0, str(TOOLS / "bin" / "pylib"))

import paramiko  # noqa: E402

REMOTE_PUBLIC = "/var/www/afisha/data"
REMOTE_ADMIN = "/opt/afisha-admin/out"
REMOTE_UPLOADS = "/var/www/afisha/uploads"
LOCAL_PUBLIC = ROOT / "app" / "data"
LOCAL_ADMIN = TOOLS / "out"
LOCAL_UPLOADS = ROOT / "app" / "uploads"

PUBLIC_FILES = ("events.json", "venues.json", "data.js")
ADMIN_PULL_FILES = (
    "admins.json", "magic-token.json", "drafts.json", "rejected.json", "trash.json",
    "sources.json", "source-groups.json", "post-sources.json", "organizers.json",
    "notifications.json", "venue-requests.json", "source-checks.json",
)
ADMIN_PUSH_FILES = (
    "drafts.json", "rejected.json", "trash.json", "sources.json", "source-groups.json",
    "post-sources.json", "organizers.json", "notifications.json", "venue-requests.json",
    "source-checks.json",
)


def connect(host: str, user: str):
    key_path = os.environ.get("SSH_KEY") or str(TOOLS / "bin" / "keys" / "afisha_vps")
    client = paramiko.SSHClient()
    client.set_missing_host_key_policy(paramiko.AutoAddPolicy())
    key_path = Path(key_path)
    if key_path.exists():
        pkey = paramiko.RSAKey.from_private_key_file(str(key_path))
        client.connect(host, username=user, pkey=pkey, timeout=25,
                       look_for_keys=False, allow_agent=False)
    else:
        client.connect(host, username=user, password=os.environ["SSH_PASS"], timeout=25,
                       look_for_keys=False, allow_agent=False)
    return client


def download_tree(sftp, remote_dir: str, local_dir: Path) -> int:
    count = 0
    local_dir.mkdir(parents=True, exist_ok=True)
    try:
        entries = sftp.listdir_attr(remote_dir)
    except OSError:
        return 0
    for entry in entries:
        remote = f"{remote_dir}/{entry.filename}"
        local = local_dir / entry.filename
        if entry.st_mode & 0o040000:
            count += download_tree(sftp, remote, local)
        else:
            local.parent.mkdir(parents=True, exist_ok=True)
            tmp = local.with_suffix(local.suffix + ".sync-tmp")
            sftp.get(remote, str(tmp))
            tmp.replace(local)
            count += 1
    return count


def upload_tree(sftp, local_dir: Path, remote_dir: str) -> int:
    count = 0
    if not local_dir.exists():
        return 0
    try:
        sftp.mkdir(remote_dir)
    except OSError:
        pass
    for path in sorted(local_dir.rglob("*")):
        if not path.is_file():
            continue
        rel = path.relative_to(local_dir).as_posix()
        remote = f"{remote_dir}/{rel}"
        remote_parent = remote.rsplit("/", 1)[0]
        try:
            sftp.mkdir(remote_parent)
        except OSError:
            pass
        sftp.put(str(path), remote)
        count += 1
    return count


def pull(args) -> int:
    client = connect(args.host, args.user)
    try:
        sftp = client.open_sftp()
        backup = LOCAL_ADMIN / "_server_pull_backup" / datetime.now().strftime("%Y%m%d-%H%M%S")
        backup.mkdir(parents=True, exist_ok=True)
        for folder in (LOCAL_ADMIN, LOCAL_PUBLIC):
            if folder.exists():
                for item in folder.glob("*.json"):
                    shutil.copy2(item, backup / item.name)
        for name in PUBLIC_FILES:
            tmp = LOCAL_PUBLIC / f"{name}.sync-tmp"
            sftp.get(f"{REMOTE_PUBLIC}/{name}", str(tmp))
            tmp.replace(LOCAL_PUBLIC / name)
        for name in ADMIN_PULL_FILES:
            tmp = LOCAL_ADMIN / f"{name}.sync-tmp"
            sftp.get(f"{REMOTE_ADMIN}/{name}", str(tmp))
            tmp.replace(LOCAL_ADMIN / name)
        uploads = download_tree(sftp, REMOTE_UPLOADS, LOCAL_UPLOADS)
        print(f"публичные файлы: {len(PUBLIC_FILES)}, файлы админки: {len(ADMIN_PULL_FILES)}, uploads: {uploads}")
        print(f"локальная копия: {LOCAL_PUBLIC.parent}")
        print(f"резервная копия локальных JSON: {backup}")
        return 0
    finally:
        client.close()


def push(args) -> int:
    client = connect(args.host, args.user)
    try:
        sftp = client.open_sftp()
        for name in PUBLIC_FILES:
            local = LOCAL_PUBLIC / name
            if local.exists():
                sftp.put(str(local), f"{REMOTE_PUBLIC}/{name}")
        for name in ADMIN_PUSH_FILES:
            local = LOCAL_ADMIN / name
            if local.exists():
                sftp.put(str(local), f"{REMOTE_ADMIN}/{name}")
        uploads = upload_tree(sftp, LOCAL_UPLOADS, REMOTE_UPLOADS)
        sftp.close()
        command = (
            "chown -R www-data:www-data /var/www/afisha/data /opt/afisha-admin/out "
            "/var/www/afisha/uploads; systemctl restart afisha-admin; sleep 2; "
            "curl -fsS https://afisha-kurgan.ru/admin/api/health"
        )
        _, stdout, stderr = client.exec_command(command, timeout=120)
        out = stdout.read().decode("utf-8", "replace").strip()
        err = stderr.read().decode("utf-8", "replace").strip()
        print(f"публичные файлы: {len(PUBLIC_FILES)}, файлы админки: {len(ADMIN_PUSH_FILES)}, uploads: {uploads}")
        if out:
            print(out)
        if err:
            print(err, file=sys.stderr)
        return 0 if "ok" in out.lower() else 1
    finally:
        client.close()


def resume(args) -> int:
    client = connect(args.host, args.user)
    try:
        command = (
            "set -e; latest=$(ls -t /etc/cron.d/afisha-automation.before-local-* | head -1); "
            "cp \"$latest\" /etc/cron.d/afisha-automation; "
            "systemctl enable --now afisha-cinema.timer; "
            "echo \"resumed from $latest\"; "
            "grep -E 'run_automation.sh (vk|concerts|aggregators|dedupe|source-agent)' /etc/cron.d/afisha-automation"
        )
        _, stdout, stderr = client.exec_command(command, timeout=60)
        out = stdout.read().decode("utf-8", "replace").strip()
        err = stderr.read().decode("utf-8", "replace").strip()
        print(out)
        if err:
            print(err, file=sys.stderr)
        return 0
    finally:
        client.close()


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("action", choices=("pull", "push", "resume"))
    ap.add_argument("--host", default="85.198.101.95")
    ap.add_argument("--user", default="root")
    args = ap.parse_args()
    if args.action == "pull":
        return pull(args)
    if args.action == "push":
        return push(args)
    return resume(args)


if __name__ == "__main__":
    raise SystemExit(main())
