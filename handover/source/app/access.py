"""Access-key gate for the public demo: key check, signed session cookie, login rate limiting."""
from __future__ import annotations

import hashlib
import hmac
import threading
import time

from . import config

COOKIE = "approvals_demo_session"
TTL_SECONDS = 12 * 3600
_WINDOW = 600
_MAX_FAILURES = 8

_failures: dict[str, list[float]] = {}
_lock = threading.Lock()


def enabled() -> bool:
    return bool(config.DEMO_ACCESS_KEY)


def _sign(payload: str) -> str:
    # Binding the signature to the key means rotating the access key signs everyone out.
    key_fp = hashlib.sha256(config.DEMO_ACCESS_KEY.encode()).hexdigest()
    return hmac.new(config.CONFIRMATION_SECRET.encode(), f"{payload}|{key_fp}".encode(), hashlib.sha256).hexdigest()


def issue_session() -> str:
    exp = str(int(time.time()) + TTL_SECONDS)
    return f"{exp}.{_sign(exp)}"


def valid_session(token: str | None) -> bool:
    if not token or "." not in token:
        return False
    exp, sig = token.split(".", 1)
    return exp.isdigit() and int(exp) > time.time() and hmac.compare_digest(sig, _sign(exp))


def check_key(candidate: str) -> bool:
    return hmac.compare_digest(hashlib.sha256(candidate.strip().encode()).digest(),
                               hashlib.sha256(config.DEMO_ACCESS_KEY.encode()).digest())


def rate_limited(client: str) -> bool:
    now = time.time()
    with _lock:
        recent = [t for t in _failures.get(client, []) if now - t < _WINDOW]
        _failures[client] = recent
        return len(recent) >= _MAX_FAILURES


def record_failure(client: str) -> None:
    with _lock:
        _failures.setdefault(client, []).append(time.time())


def safe_next(target: str | None) -> str:
    if not target or not target.startswith("/") or target.startswith("//") or "\\" in target:
        return "/"
    return target


# ---------------------------------------------------------------- rule administration

ADMIN_COOKIE = "approvals_demo_admin"
ADMIN_TTL_SECONDS = 2 * 3600


def admin_configured() -> bool:
    return bool(config.DEMO_ADMIN_KEY)


def _admin_sign(exp: str) -> str:
    key_fp = hashlib.sha256(config.DEMO_ADMIN_KEY.encode()).hexdigest()
    return hmac.new(config.CONFIRMATION_SECRET.encode(), f"admin:{exp}|{key_fp}".encode(), hashlib.sha256).hexdigest()


def issue_admin() -> str:
    exp = str(int(time.time()) + ADMIN_TTL_SECONDS)
    return f"{exp}.{_admin_sign(exp)}"


def is_admin(token: str | None) -> bool:
    if not admin_configured():
        return not enabled()  # local development without any keys
    if not token or "." not in token:
        return False
    exp, sig = token.split(".", 1)
    return exp.isdigit() and int(exp) > time.time() and hmac.compare_digest(sig, _admin_sign(exp))


def check_admin_key(candidate: str) -> bool:
    return admin_configured() and hmac.compare_digest(hashlib.sha256(candidate.strip().encode()).digest(),
                                                      hashlib.sha256(config.DEMO_ADMIN_KEY.encode()).digest())
