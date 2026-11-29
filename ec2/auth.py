# EC2 - public domain (Unlicense). See LICENSE.
"""PIN hashing, signed seat cookies, CSRF origin checks, and rate limits."""
from __future__ import annotations

import hashlib
import hmac
import os
import secrets
import time
from dataclasses import dataclass, field
from typing import Any
from urllib.parse import urlparse

from . import paths

COOKIE_NAME = "ec2_seat"
COOKIE_MAX_AGE = 14 * 24 * 3600  # 14 days
PIN_MIN, PIN_MAX = 4, 64

# scrypt parameters. Tests may lower N via EC2_SCRYPT_N (must be a power of two).
def _scrypt_n() -> int:
    try:
        n = int(os.environ.get("EC2_SCRYPT_N", "16384"))
    except ValueError:
        n = 16384
    # hashlib requires N to be a power of 2, >= 2.
    if n < 2 or n & (n - 1):
        n = 16384
    return n


SCRYPT_R = 8
SCRYPT_P = 1
SCRYPT_DKLEN = 32
SALT_LEN = 16


def hash_pin(pin: str) -> dict:
    pin = _check_pin(pin)
    salt = secrets.token_bytes(SALT_LEN)
    n = _scrypt_n()
    digest = hashlib.scrypt(
        pin.encode("utf-8"), salt=salt, n=n, r=SCRYPT_R, p=SCRYPT_P, dklen=SCRYPT_DKLEN,
    )
    return {
        "alg": "scrypt",
        "n": n,
        "r": SCRYPT_R,
        "p": SCRYPT_P,
        "salt": salt.hex(),
        "hash": digest.hex(),
    }


def verify_pin(pin: str, record: dict | None) -> bool:
    if not record or not isinstance(record, dict):
        return False
    try:
        given = str(pin or "")
        if not (PIN_MIN <= len(given) <= PIN_MAX):
            # Still run a dummy compare? Just reject; don't leak length much.
            return False
        salt = bytes.fromhex(str(record.get("salt") or ""))
        expected = bytes.fromhex(str(record.get("hash") or ""))
        n = int(record.get("n") or _scrypt_n())
        r = int(record.get("r") or SCRYPT_R)
        p = int(record.get("p") or SCRYPT_P)
        dklen = len(expected) or SCRYPT_DKLEN
        digest = hashlib.scrypt(
            given.encode("utf-8"), salt=salt, n=n, r=r, p=p, dklen=dklen,
        )
        return hmac.compare_digest(digest, expected)
    except (ValueError, TypeError, OverflowError):
        return False


def _check_pin(pin: str) -> str:
    if pin is None:
        raise ValueError("Please choose a seat PIN / passcode.")
    text = str(pin)
    if len(text) < PIN_MIN or len(text) > PIN_MAX:
        raise ValueError(f"PIN must be between {PIN_MIN} and {PIN_MAX} characters.")
    if text != text.strip() or any(ord(c) < 32 for c in text):
        raise ValueError("PIN contains invalid characters.")
    return text


# --------------------------------------------------------------------------- secret / cookies

def load_or_create_secret(root) -> bytes:
    path = paths.secret_path(root)
    if path.is_file():
        data = path.read_bytes()
        if len(data) >= 32:
            return data[:32] if len(data) > 32 else data
    data = secrets.token_bytes(32)
    path.parent.mkdir(parents=True, exist_ok=True)
    try:
        fd = os.open(str(path), os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
        try:
            os.write(fd, data)
        finally:
            os.close(fd)
    except FileExistsError:
        existing = path.read_bytes()
        if len(existing) >= 32:
            return existing[:32]
        raise
    try:
        os.chmod(path, 0o600)
    except OSError:
        pass
    return data


def sign_cookie(secret: bytes, game_id: str, seat: int, expires: int | None = None) -> str:
    exp = int(expires or (time.time() + COOKIE_MAX_AGE))
    nonce = secrets.token_hex(8)
    payload = f"{game_id}:{int(seat)}:{exp}:{nonce}"
    sig = hmac.new(secret, payload.encode("utf-8"), hashlib.sha256).hexdigest()
    return f"{payload}:{sig}"


def parse_cookie(secret: bytes, value: str | None) -> dict | None:
    if not value or not secret:
        return None
    parts = str(value).split(":")
    if len(parts) != 5:
        return None
    game_id, seat_s, exp_s, nonce, sig = parts
    payload = f"{game_id}:{seat_s}:{exp_s}:{nonce}"
    expect = hmac.new(secret, payload.encode("utf-8"), hashlib.sha256).hexdigest()
    if not hmac.compare_digest(expect, sig):
        return None
    try:
        exp = int(exp_s)
        seat = int(seat_s)
    except ValueError:
        return None
    if exp < time.time():
        return None
    try:
        game_id = paths.validate_game_id(game_id)
    except paths.PathError:
        return None
    if seat < 1 or seat > 25:
        return None
    return {"game_id": game_id, "seat": seat, "exp": exp}


def cookie_header(value: str, *, https: bool = False, max_age: int = COOKIE_MAX_AGE) -> str:
    # Path=/ so the same cookie works at `/` and `/ec2/`.
    parts = [
        f"{COOKIE_NAME}={value}",
        "Path=/",
        "HttpOnly",
        "SameSite=Lax",
        f"Max-Age={int(max_age)}",
    ]
    if https:
        parts.append("Secure")
    return "; ".join(parts)


def clear_cookie_header(*, https: bool = False) -> str:
    parts = [
        f"{COOKIE_NAME}=",
        "Path=/",
        "HttpOnly",
        "SameSite=Lax",
        "Max-Age=0",
    ]
    if https:
        parts.append("Secure")
    return "; ".join(parts)


def cookies_from_header(header: str | None) -> dict[str, str]:
    out: dict[str, str] = {}
    if not header:
        return out
    for part in header.split(";"):
        if "=" not in part:
            continue
        k, _, v = part.strip().partition("=")
        if k:
            out[k.strip()] = v
    return out


# --------------------------------------------------------------------------- CSRF / origin

def origin_ok(headers: Any, host: str | None) -> bool:
    """If the browser sent Origin or Referer, it must match this Host."""
    origin = ""
    referer = ""
    if headers is not None:
        try:
            origin = (headers.get("Origin") or "").strip()
            referer = (headers.get("Referer") or "").strip()
        except Exception:  # noqa: BLE001
            return False
    if not origin and not referer:
        # API clients and unit tests (no browser origin). Browser POSTs send Origin.
        return True
    target = _host_from_url(origin) if origin else _host_from_url(referer)
    expect = (host or "").split(",")[0].strip().lower()
    if ":" in expect and not expect.rsplit(":", 1)[-1].isdigit():
        # Already host:port or odd; compare netloc-style.
        pass
    if not expect:
        return True
    return target == expect or target.split(":")[0] == expect.split(":")[0]


def _host_from_url(url: str) -> str:
    try:
        parsed = urlparse(url)
        return (parsed.netloc or "").lower()
    except Exception:  # noqa: BLE001
        return ""


def request_is_https(headers: Any, environ: bool = False) -> bool:
    if headers is not None:
        proto = (headers.get("X-Forwarded-Proto") or headers.get("Forwarded") or "")
        if "https" in proto.lower():
            return True
    return False


# --------------------------------------------------------------------------- rate limit

@dataclass
class RateLimiter:
    """Simple in-memory sliding window. Fine for a single process."""

    window_s: float = 60.0
    max_events: int = 8
    _hits: dict[str, list[float]] = field(default_factory=dict)

    def allow(self, key: str) -> bool:
        now = time.monotonic()
        bucket = [t for t in self._hits.get(key, []) if now - t < self.window_s]
        if len(bucket) >= self.max_events:
            self._hits[key] = bucket
            return False
        bucket.append(now)
        self._hits[key] = bucket
        return True
