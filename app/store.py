from __future__ import annotations

import json
import os
import threading
from datetime import date
from typing import Callable

from . import config, seed


class Store:
    """JSON-file state shared by the web app and the F&O mock MCP server (reloads on external change)."""

    def __init__(self, path=config.STATE_FILE) -> None:
        self.path = path
        self._lock = threading.RLock()
        self._state: dict | None = None
        self._mtime: int | None = None

    def _load(self) -> dict:
        if not self.path.exists():
            seed.generate()
        mtime = self.path.stat().st_mtime_ns
        if self._state is None or mtime != self._mtime:
            self._state = json.loads(self.path.read_text(encoding="utf-8"))
            self._mtime = mtime
        return self._state

    def read(self) -> dict:
        with self._lock:
            return self._load()

    def update(self, fn: Callable[[dict], object]):
        with self._lock:
            state = self._load()
            result = fn(state)
            tmp = self.path.with_suffix(".tmp")
            tmp.write_text(json.dumps(state, indent=2), encoding="utf-8")
            os.replace(tmp, self.path)
            self._mtime = self.path.stat().st_mtime_ns
            return result

    def reset(self, today: date | None = None) -> dict:
        with self._lock:
            seed.generate(today)
            self._state = None
            return self._load()

    def version(self) -> int:
        return self.path.stat().st_mtime_ns if self.path.exists() else 0

    # Write tools. The mock systems verify the confirmation token exactly like the live MCP servers do.
    def memo_decide(self, memo_id: str, action: str, comment: str, token: str, actor: str, today: date) -> dict:
        from . import memo_portal
        return self.update(lambda s: memo_portal.decide(s, memo_id, action, comment, token, actor, today))

    def invoice_action(self, invoice_id: str, action: str, comment: str, token: str, actor: str, today: date) -> dict:
        from . import fo
        return self.update(lambda s: fo.workflow_action(s, invoice_id, action, comment, token, actor, today))

    def acting_as(self, system: str) -> str:
        return "demo data (simulated system of record)"

    @property
    def live(self) -> bool:
        return False


def _select():
    if config.ERP_MODE == "mcp" or config.MEMO_MODE == "mcp":
        from .live import LiveStore
        return LiveStore(Store())
    return Store()


store = _select()
