#!/usr/bin/env python3
"""Генерирует VAPID-ключи для web push.

    python tools/gen_vapid.py            # создать, если нет
    python tools/gen_vapid.py --force    # пересоздать

Файл: tools/bin/vapid.json (private_pem, public_b64, subject).
Тот же файл нужно положить на сервер рядом с analytics_server.py.
"""

from __future__ import annotations

import argparse
import base64
import json
import sys
from pathlib import Path

import sys
from pathlib import Path as _P
sys.path.insert(0, str(_P(__file__).resolve().parent / "bin" / "pylib"))

from cryptography.hazmat.primitives.asymmetric import ec
from cryptography.hazmat.primitives import serialization

ROOT = Path(__file__).resolve().parent
OUT = ROOT / "bin" / "vapid.json"


def b64url(data: bytes) -> str:
    return base64.urlsafe_b64encode(data).decode("ascii").rstrip("=")


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--force", action="store_true")
    ap.add_argument("--subject", default="mailto:admin@afisha-kurgan.ru")
    args = ap.parse_args()

    if OUT.exists() and not args.force:
        data = json.loads(OUT.read_text(encoding="utf-8"))
        print("ключи уже есть:", OUT)
        print("публичный ключ:", data["public_b64"][:24] + "…")
        return 0

    key = ec.generate_private_key(ec.SECP256R1())
    private_pem = key.private_bytes(
        encoding=serialization.Encoding.PEM,
        format=serialization.PrivateFormat.PKCS8,
        encryption_algorithm=serialization.NoEncryption(),
    ).decode("ascii")

    public_raw = key.public_key().public_bytes(
        encoding=serialization.Encoding.X962,
        format=serialization.PublicFormat.UncompressedPoint,
    )

    OUT.parent.mkdir(parents=True, exist_ok=True)
    OUT.write_text(json.dumps({
        "private_pem": private_pem,
        "public_b64": b64url(public_raw),
        "subject": args.subject,
    }, indent=2), encoding="utf-8")

    print("ключи созданы:", OUT)
    print("публичный ключ:", b64url(public_raw))
    return 0


if __name__ == "__main__":
    sys.exit(main())
