#!/usr/bin/env python3
"""Web Push: шифрование по RFC 8291 (aes128gcm) и отправка с VAPID (ES256).

Используется tools/push_reminders.py. Тест шифрования: tools/test_webpush.py.

    from webpush import load_vapid, build_body, send
"""

from __future__ import annotations

import base64
import json
import os
import struct
import time
import urllib.request
from pathlib import Path

import sys
from pathlib import Path as _P
sys.path.insert(0, str(_P(__file__).resolve().parent / "bin" / "pylib"))

from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import ec
from cryptography.hazmat.primitives.ciphers.aead import AESGCM
from cryptography.hazmat.primitives.kdf.hkdf import HKDF

DEFAULT_VAPID = Path(__file__).resolve().parent / "bin" / "vapid.json"


def b64url_decode(value: str) -> bytes:
    pad = "=" * (-len(value) % 4)
    return base64.urlsafe_b64decode(value + pad)


def b64url(data: bytes) -> str:
    return base64.urlsafe_b64encode(data).decode("ascii").rstrip("=")


def load_vapid(path: Path | None = None) -> dict:
    path = path or Path(os.environ.get("AFISHA_VAPID", DEFAULT_VAPID))
    data = json.loads(path.read_text(encoding="utf-8"))
    key = serialization.load_pem_private_key(data["private_pem"].encode(), password=None)
    return {"key": key, "public_b64": data["public_b64"], "subject": data.get("subject", "mailto:admin@example.com")}


def hkdf(salt: bytes, ikm: bytes, info: bytes, length: int) -> bytes:
    return HKDF(algorithm=hashes.SHA256(), length=length, salt=salt, info=info).derive(ikm)


def build_body(subscription: dict, message: bytes) -> bytes:
    """Шифрует сообщение для подписки браузера (RFC 8291, aes128gcm)."""
    ua_public = b64url_decode(subscription["keys"]["p256dh"])
    auth_secret = b64url_decode(subscription["keys"]["auth"])

    as_key = ec.generate_private_key(ec.SECP256R1())
    as_public = as_key.public_key().public_bytes(
        encoding=serialization.Encoding.X962,
        format=serialization.PublicFormat.UncompressedPoint,
    )
    ua_key = ec.EllipticCurvePublicKey.from_encoded_point(ec.SECP256R1(), ua_public)
    shared = as_key.exchange(ec.ECDH(), ua_key)

    key_info = b"WebPush: info\x00" + ua_public + as_public
    ikm = hkdf(auth_secret, shared, key_info, 32)

    salt = os.urandom(16)
    cek = hkdf(salt, ikm, b"Content-Encoding: aes128gcm\x00", 16)
    nonce = hkdf(salt, ikm, b"Content-Encoding: nonce\x00", 12)

    plaintext = message + b"\x02"  # разделитель последней записи
    ciphertext = AESGCM(cek).encrypt(nonce, plaintext, None)

    rs = 4096
    header = salt + struct.pack("!I", rs) + bytes([len(as_public)]) + as_public
    return header + ciphertext


def vapid_headers(vapid: dict, audience: str) -> dict:
    header = {"typ": "JWT", "alg": "ES256"}
    claims = {
        "aud": audience,
        "exp": int(time.time()) + 12 * 3600,
        "sub": vapid["subject"],
    }
    signing_input = b64url(json.dumps(header, separators=(",", ":")).encode()) + "." + \
        b64url(json.dumps(claims, separators=(",", ":")).encode())
    der = vapid["key"].sign(signing_input.encode(), ec.ECDSA(hashes.SHA256()))
    # DER → r||s (64 байта)
    r_len = der[3]
    r = int.from_bytes(der[4:4 + r_len], "big")
    s_start = 4 + r_len + 1
    s_len = der[s_start]
    s = int.from_bytes(der[s_start + 1:s_start + 1 + s_len], "big")
    raw = r.to_bytes(32, "big") + s.to_bytes(32, "big")
    jwt = signing_input + "." + b64url(raw)
    return {
        "Authorization": f"vapid t={jwt}, k={vapid['public_b64']}",
        "Content-Encoding": "aes128gcm",
        "Content-Type": "application/octet-stream",
        "TTL": "86400",
        "Urgency": "normal",
    }


def send(subscription: dict, payload: dict, vapid: dict, timeout: int = 15) -> tuple[bool, int]:
    endpoint = subscription.get("endpoint") or ""
    if not endpoint:
        return False, 0
    body = build_body(subscription, json.dumps(payload, ensure_ascii=False).encode())
    audience = "/".join(endpoint.split("/")[:3])
    headers = vapid_headers(vapid, audience)
    req = urllib.request.Request(endpoint, data=body, headers=headers, method="POST")
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            return True, resp.status
    except urllib.error.HTTPError as exc:
        return False, exc.code
    except Exception:
        return False, 0
