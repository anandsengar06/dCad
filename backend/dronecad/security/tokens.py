"""Signed session tokens:  base64url(payload JSON) "." base64url(HMAC-SHA256(secret, payload)).

The secret is per install (32 random bytes in <state>/secrets/session_key, created on first use, owner-only permissions).
A token is only accepted when the signature verifies, it has not expired, and the server-side session it names is still
open (so logout, password change and disabling an account take effect immediately)."""
from __future__ import annotations

import base64
import hashlib
import hmac
import json
import os
import time
from pathlib import Path


class TokenError(Exception):
    def __init__(self, code: str, message: str):
        super().__init__(f"{code}: {message}")
        self.code, self.message = code, message


def _b64e(b: bytes) -> str:
    return base64.urlsafe_b64encode(b).rstrip(b"=").decode("ascii")


def _b64d(s: str) -> bytes:
    return base64.urlsafe_b64decode(s + "=" * (-len(s) % 4))


def load_or_create_secret(state_dir: Path) -> bytes:
    d = Path(state_dir) / "secrets"
    d.mkdir(parents=True, exist_ok=True)
    f = d / "session_key"
    if not f.exists():
        tmp = d / f".session_key.{os.getpid()}.tmp"
        fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
        with os.fdopen(fd, "wb") as fh:
            fh.write(os.urandom(32))
        try:
            os.link(tmp, f)                     # atomic create-if-absent: two processes starting together agree on one key
        except FileExistsError:
            pass
        except OSError:
            if not f.exists():
                os.replace(tmp, f)
        if tmp.exists():
            tmp.unlink()
    key = f.read_bytes()
    if len(key) < 32:
        raise RuntimeError(f"AUTH_SECRET_INVALID: {f} is shorter than 32 bytes. Delete it to create a new one "
                           "(this logs everybody out).")
    return key


class TokenSigner:
    def __init__(self, secret: bytes, clock=time.time):
        self._secret, self._clock = secret, clock

    def sign(self, payload: dict, ttl_s: float) -> str:
        now = int(self._clock())
        body = {**payload, "iat": now, "exp": now + int(ttl_s)}
        raw = json.dumps(body, sort_keys=True, separators=(",", ":")).encode()
        sig = hmac.new(self._secret, raw, hashlib.sha256).digest()
        return f"{_b64e(raw)}.{_b64e(sig)}"

    def verify(self, token: str) -> dict:
        try:
            a, b = token.split(".")
            raw, sig = _b64d(a), _b64d(b)
        except (ValueError, AttributeError):
            raise TokenError("TOKEN_INVALID", "the session token is malformed")
        if not hmac.compare_digest(hmac.new(self._secret, raw, hashlib.sha256).digest(), sig):
            raise TokenError("TOKEN_INVALID", "the session token signature does not verify")
        try:
            body = json.loads(raw)
        except ValueError:
            raise TokenError("TOKEN_INVALID", "the session token payload is not JSON")
        if int(body.get("exp", 0)) <= int(self._clock()):
            raise TokenError("TOKEN_EXPIRED", "the session has expired")
        return body
