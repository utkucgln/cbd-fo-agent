"""Human-in-the-loop confirmation: pending requests and item-bound, single-use, expiring tokens."""
from __future__ import annotations

import base64
import hashlib
import hmac
import json
import secrets
import threading
import time
import uuid

from . import config, identity

ALLOWED_ACTIONS = {"memo": {"approve", "return"}, "invoice": {"approve", "requestChange"}}


class ConfirmationError(Exception):
    pass


def _b64(data: bytes) -> str:
    return base64.urlsafe_b64encode(data).decode().rstrip("=")


def _unb64(s: str) -> bytes:
    return base64.urlsafe_b64decode(s + "=" * (-len(s) % 4))


def _comment_hash(comment: str) -> str:
    return hashlib.sha256(comment.strip().encode()).hexdigest()[:32]


def _sign(payload: str) -> str:
    return _b64(hmac.new(config.CONFIRMATION_SECRET.encode(), payload.encode(), hashlib.sha256).digest())


def validate_action(system: str, action: str) -> None:
    if system == "invoice" and action.lower() == "reject":
        raise ConfirmationError("Invoices are never rejected. Use 'requestChange' to return it to the Technology Finance initiator (Invoice guide, step 9).")
    if action not in ALLOWED_ACTIONS.get(system, set()):
        raise ConfirmationError(f"Action '{action}' is not allowed for {system}. Allowed: {sorted(ALLOWED_ACTIONS.get(system, []))}.")


_used_nonces: set[str] = set()
_lock = threading.Lock()


def mint_token(system: str, item_id: str, action: str, comment: str, actor: str) -> str:
    validate_action(system, action)
    payload = _b64(json.dumps({
        "s": system, "i": item_id, "a": action, "c": _comment_hash(comment), "u": actor,
        "exp": int(time.time()) + config.CONFIRMATION_TTL_SECONDS, "n": secrets.token_hex(8),
    }).encode())
    return f"{payload}.{_sign(payload)}"


def verify_token(token: str | None, system: str, item_id: str, action: str, comment: str) -> dict:
    """Raises ConfirmationError unless the token is valid, unexpired, unused and bound to exactly this item/action/comment."""
    if not token or "." not in token:
        raise ConfirmationError("A confirmation token is required for write actions.")
    payload, sig = token.rsplit(".", 1)
    if not hmac.compare_digest(sig, _sign(payload)):
        raise ConfirmationError("Invalid confirmation token signature.")
    claims = json.loads(_unb64(payload))
    if claims["exp"] < time.time():
        raise ConfirmationError("Confirmation token expired.")
    if (claims["s"], claims["i"], claims["a"], claims["c"]) != (system, item_id, action, _comment_hash(comment)):
        raise ConfirmationError("Confirmation token is not bound to this item, action and comment.")
    with _lock:
        if claims["n"] in _used_nonces:
            raise ConfirmationError("Confirmation token already used.")
        _used_nonces.add(claims["n"])
    return claims


# Pending confirmation requests shown to the user as cards.
_pending: dict[str, dict] = {}


def create_request(items: list[dict], session_id: str | None, requested_by: str) -> dict:
    for it in items:
        validate_action(it["system"], it["action"])
    req = {
        "confirmationId": f"CONF-{uuid.uuid4().hex[:8].upper()}",
        "sessionId": session_id,
        "requestedBy": requested_by,
        "owner": identity.current().oid,
        "createdAt": time.time(),
        "expiresAt": time.time() + config.CONFIRMATION_TTL_SECONDS,
        "status": "awaiting_user",
        "items": items,
    }
    with _lock:
        _pending[req["confirmationId"]] = req
    return req


def take_request(confirmation_id: str) -> dict:
    with _lock:
        req = _pending.get(confirmation_id)
        if not req or req["status"] != "awaiting_user" or req.get("owner") != identity.current().oid:
            raise ConfirmationError("Confirmation request not found or already handled.")
        if req["expiresAt"] < time.time():
            req["status"] = "expired"
            raise ConfirmationError("Confirmation request expired. Ask the agent to prepare it again.")
        req["status"] = "processing"
        return req


def finish_request(confirmation_id: str, status: str) -> None:
    with _lock:
        if confirmation_id in _pending:
            _pending[confirmation_id]["status"] = status
