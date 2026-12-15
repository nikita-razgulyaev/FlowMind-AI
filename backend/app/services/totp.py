"""RFC 6238 TOTP (stdlib only — без pyotp)."""
from __future__ import annotations

import base64
import hashlib
import hmac
import os
import struct
import time


def generate_secret(nbytes: int = 20) -> str:
    return base64.b32encode(os.urandom(nbytes)).decode("ascii").rstrip("=")


def _normalize_secret(secret: str) -> bytes:
    s = (secret or "").strip().upper().replace(" ", "")
    # pad base32
    pad = (-len(s)) % 8
    s = s + ("=" * pad)
    return base64.b32decode(s, casefold=True)


def totp_code(secret: str, for_time: float | None = None, step: int = 30, digits: int = 6) -> str:
    counter = int((for_time if for_time is not None else time.time()) // step)
    key = _normalize_secret(secret)
    msg = struct.pack(">Q", counter)
    digest = hmac.new(key, msg, hashlib.sha1).digest()
    offset = digest[-1] & 0x0F
    code_int = struct.unpack(">I", digest[offset : offset + 4])[0] & 0x7FFFFFFF
    code = code_int % (10**digits)
    return str(code).zfill(digits)


def match_step(secret: str, code: str, *, window: int = 1, step: int = 30) -> int | None:
    """Номер 30-секундного интервала, которому соответствует код (с допуском ±window), либо None."""
    if not secret or not code:
        return None
    raw = "".join(ch for ch in str(code) if ch.isdigit())
    if len(raw) != 6:
        return None
    now = time.time()
    for w in range(-window, window + 1):
        t = now + w * step
        if hmac.compare_digest(totp_code(secret, for_time=t, step=step), raw):
            return int(t // step)
    return None


def verify_totp(secret: str, code: str, *, window: int = 1, step: int = 30) -> bool:
    return match_step(secret, code, window=window, step=step) is not None


def provisioning_uri(secret: str, email: str, issuer: str = "FlowMind AI") -> str:
    from urllib.parse import quote

    label = quote(f"{issuer}:{email}")
    iss = quote(issuer)
    # secret without padding for google authenticator compatibility
    s = secret.rstrip("=")
    return f"otpauth://totp/{label}?secret={s}&issuer={iss}&algorithm=SHA1&digits=6&period=30"


def generate_recovery_codes(n: int = 8) -> list[str]:
    """Одноразовые коды вида XXXX-XXXX."""
    codes = []
    for _ in range(n):
        raw = os.urandom(4).hex().upper()
        codes.append(f"{raw[:4]}-{raw[4:]}")
    return codes
