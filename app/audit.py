"""Append-only audit trail (local stand-in for the Cosmos DB `decisions` container)."""
from __future__ import annotations

import json
import threading
import uuid
from datetime import datetime, timezone

from . import config

_lock = threading.Lock()


def log(event: str, **fields) -> str:
    record = {"id": uuid.uuid4().hex[:12], "ts": datetime.now(timezone.utc).isoformat(timespec="seconds"), "event": event, **fields}
    config.RUNTIME_DIR.mkdir(parents=True, exist_ok=True)
    with _lock, config.AUDIT_FILE.open("a", encoding="utf-8") as f:
        f.write(json.dumps(record, default=str) + "\n")
    return record["id"]


def recent(limit: int = 200) -> list[dict]:
    if not config.AUDIT_FILE.exists():
        return []
    with _lock:
        lines = config.AUDIT_FILE.read_text(encoding="utf-8").splitlines()
    return [json.loads(x) for x in reversed(lines[-limit:]) if x.strip()]


def clear() -> None:
    with _lock:
        config.AUDIT_FILE.unlink(missing_ok=True)
