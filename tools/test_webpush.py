#!/usr/bin/env python3
"""Проверки web push без браузера: шифрование и подпись VAPID.

    python tools/test_webpush.py
"""

from __future__ import annotations

import base64
import json
import os
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent / "bin" / "pylib"))

from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import ec
from cryptography.hazmat.primitives.ciphers.aead import AESGCM
from cryptography.hazmat.primitives.kdf.hkdf import HKDF

sys.path.insert(0, str(Path(__file__).resolve().parent))
import webpush

failures = 0


def check(name: str, ok: bool, detail: str = "") -> None:
    global failures
    if ok:
        print(f"  ✓ {name}")
    else:
        failures += 1
        print(f"  ✗ {name} {detail}")


def make_subscription():
    ua_key = ec.generate_private_key(ec.SECP256R1())
    ua_public = ua_key.public_key().public_bytes(
        encoding=serialization.Encoding.X962,
        format=serialization.PublicFormat.UncompressedPoint,
    )
    auth = os.urandom(16)
    return {
        "endpoint": "https://push.example.com/abc",
        "keys": {"p256dh": webpush.b64url(ua_public), "auth": webpush.b64url(auth)},
    }, ua_key, ua_public, auth


def decrypt(body: bytes, ua_key, ua_public: bytes, auth: bytes) -> bytes:
    salt = body[:16]
    rs = int.from_bytes(body[16:20], "big")
    idlen = body[20]
    as_public = body[21:21 + idlen]
    ciphertext = body[21 + idlen:]

    as_key = ec.EllipticCurvePublicKey.from_encoded_point(ec.SECP256R1(), as_public)
    shared = ua_key.exchange(ec.ECDH(), as_key)
    key_info = b"WebPush: info\x00" + ua_public + as_public
    ikm = HKDF(algorithm=hashes.SHA256(), length=32, salt=auth, info=key_info).derive(shared)
    cek = HKDF(algorithm=hashes.SHA256(), length=16, salt=salt,
               info=b"Content-Encoding: aes128gcm\x00").derive(ikm)
    nonce = HKDF(algorithm=hashes.SHA256(), length=12, salt=salt,
                 info=b"Content-Encoding: nonce\x00").derive(ikm)
    return AESGCM(cek).decrypt(nonce, ciphertext, None)


print("Web Push:")

sub, ua_key, ua_public, auth = make_subscription()
message = json.dumps({"title": "Завтра: Щелкунчик", "body": "Филармония · 12:00"}, ensure_ascii=False).encode()
body = webpush.build_body(sub, message)
check("тело содержит заголовок 86 байт", len(body) > 86, f"длина {len(body)}")

plain = decrypt(body, ua_key, ua_public, auth)
check("расшифровывается обратно", plain.rstrip(b"\x02") == message)
check("есть разделитель записи", plain.endswith(b"\x02"))

vapid = webpush.load_vapid()
headers = webpush.vapid_headers(vapid, "https://push.example.com")
auth_header = headers.get("Authorization", "")
check("заголовок Authorization с vapid", auth_header.startswith("vapid t=") and ", k=" in auth_header)

token = auth_header.split("t=")[1].split(",")[0]
parts = token.split(".")
check("JWT из трёх частей", len(parts) == 3)

header_json = json.loads(base64.urlsafe_b64decode(parts[0] + "=="))
check("alg ES256", header_json.get("alg") == "ES256")

claims = json.loads(base64.urlsafe_b64decode(parts[1] + "=="))
check("aud совпадает", claims.get("aud") == "https://push.example.com")

signature = base64.urlsafe_b64decode(parts[2] + "==")
check("подпись 64 байта", len(signature) == 64, f"{len(signature)}")

# проверка подписи публичным ключом
public_key = ec.EllipticCurvePublicKey.from_encoded_point(
    ec.SECP256R1(), webpush.b64url_decode(vapid["public_b64"]))
try:
    from cryptography.hazmat.primitives.asymmetric.utils import encode_dss_signature
    r = int.from_bytes(signature[:32], "big")
    s_part = int.from_bytes(signature[32:], "big")
    der = encode_dss_signature(r, s_part)
    public_key.verify(der, (parts[0] + "." + parts[1]).encode(), ec.ECDSA(hashes.SHA256()))
    check("подпись VAPID верна", True)
except Exception as exc:  # noqa: BLE001
    check("подпись VAPID верна", False, type(exc).__name__)

print(f"\nИтог: {'все проверки прошли' if failures == 0 else str(failures) + ' проверок упало'}")
sys.exit(1 if failures else 0)
