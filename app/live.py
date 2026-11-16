"""Live systems of record behind the same state shape the check engine uses.

ERP_MODE=mcp: vendors, purchase orders, vendor invoices and workflow work items come from the Dynamics 365 ERP MCP
server (normally through the Citadel gateway), mapped by config/erp-mapping*.json. Decisions call the mapped workflow
actions on behalf of the signed-in approver.
MEMO_MODE=mcp: memos, the VCR register and memo attachments come from the memo portal MCP server
(app.memo_mcp_server), which fronts the SharePoint memo list.

Snapshots are cached per user for a short time so the queue, briefs and the agent see a consistent view.
"""
from __future__ import annotations

import base64
import hashlib
import json
import re
import threading
import time
from datetime import date
from pathlib import Path

from . import auth, config, identity, mcp_client

SNAPSHOT_SECONDS = 60
DOC_CACHE = config.RUNTIME_DIR / "doc-cache"
_SAFE = re.compile(r"[^A-Za-z0-9._-]")


def load_mapping(path: Path) -> dict:
    return json.loads(path.read_text(encoding="utf-8"))


def _fill(template, values: dict):
    """Substitute {placeholders}; a value that is exactly one placeholder keeps its type (dicts, numbers)."""
    if isinstance(template, str):
        m = re.fullmatch(r"\{(\w+)\}", template)
        if m:
            return values.get(m.group(1))
        return template.format(**{k: v for k, v in values.items() if isinstance(v, (str, int, float))})
    if isinstance(template, dict):
        return {k: _fill(v, values) for k, v in template.items()}
    if isinstance(template, list):
        return [_fill(v, values) for v in template]
    return template


def odata_filter(filters: dict) -> str:
    def lit(v):
        return str(v).lower() if isinstance(v, bool) else (str(v) if isinstance(v, (int, float)) else "'" + str(v).replace("'", "''") + "'")
    return " and ".join(f"{k} eq {lit(v)}" for k, v in filters.items())


def map_row(row: dict, fields: dict, defaults: dict | None = None) -> dict:
    """our_field <- source column name; a nested dict maps a composite value; any other value is a constant."""
    out = dict(defaults or {})
    for ours, theirs in fields.items():
        if isinstance(theirs, str):
            out[ours] = row.get(theirs)
        elif isinstance(theirs, dict):
            out[ours] = map_row(row, theirs)
        else:
            out[ours] = theirs
    return out


def _rows(result) -> list[dict]:
    if isinstance(result, list):
        return result
    if isinstance(result, dict):
        return result.get("value") or result.get("rows") or result.get("items") or []
    return []


class ErpSource:
    """Dynamics 365 ERP MCP server through the tool contract described in the mapping file."""

    def __init__(self, mapping: dict, url: str) -> None:
        self.m = mapping
        self.url = url

    def _token(self) -> str | None:
        return auth.downstream_token(f"{config.ERP_RESOURCE}/.default") if config.ERP_RESOURCE else None

    def _find_call(self, spec: dict) -> tuple[str, dict]:
        find = self.m["find"]
        filters = spec.get("filter") or {}
        values = {"entity": spec["entity"], "top": spec.get("top", 500),
                  "filters": odata_filter(filters) if find.get("filterStyle") == "odata" else filters}
        return find["tool"], _fill(find["args"], values)

    def load(self) -> dict:
        order = ["vendors", "purchaseOrders", "invoices", "workItems"]
        specs = [self.m["entities"][k] for k in order]
        results = mcp_client.batch(self.url, [self._find_call(s) for s in specs], token=self._token(), timeout=90)
        out = {k: [map_row(r, s["fields"], s.get("defaults")) for r in _rows(res)] for k, s, res in zip(order, specs, results)}
        for inv in out["invoices"]:
            inv.setdefault("Attachments", [])
            if not isinstance(inv.get("Attachments"), list):
                inv["Attachments"] = []
        fx = self.m.get("fx")
        out["fx"] = fx if isinstance(fx, dict) else {"AED": 1.0}
        return out

    def attachments(self, invoice_ids: list[str]) -> dict[str, list[dict]]:
        spec = self.m.get("attachments") or {}
        if not spec.get("tool") or not invoice_ids:
            return {}
        calls = [(spec["tool"], _fill(spec["args"], {"invoiceId": i})) for i in invoice_ids]
        res = mcp_client.batch(self.url, calls, token=self._token())
        return {i: [map_row(a, spec["fields"]) for a in _rows(r)] for i, r in zip(invoice_ids, res)}

    def can_download(self) -> bool:
        return bool((self.m.get("attachments") or {}).get("download"))

    def download(self, doc_ref: str) -> dict:
        spec = self.m["attachments"]["download"]
        return mcp_client.call(self.url, spec["tool"], _fill(spec["args"], {"docRef": doc_ref}), token=self._token(), timeout=90)

    def workflow_action(self, invoice_id: str, action: str, comment: str, token: str) -> dict:
        spec = self.m["actions"].get(action)
        if not spec:
            raise ValueError(f"No ERP action mapped for '{action}'.")
        args = _fill(spec["args"], {"invoiceId": invoice_id, "comment": comment, "confirmationToken": token})
        out = mcp_client.call(self.url, self.m.get("invokeTool", "api_invoke_action"), args, token=self._token(), timeout=90)
        if isinstance(out, dict) and out.get("error"):
            raise RuntimeError(str(out["error"]))
        return out if isinstance(out, dict) else {"result": out}


class MemoSource:
    """Memo portal MCP server (our own contract, see app/memo_mcp_server.py)."""

    def __init__(self, url: str) -> None:
        self.url = url

    def _token(self) -> str | None:
        return auth.downstream_token(config.MEMO_MCP_SCOPE) if config.MEMO_MCP_SCOPE else None

    def load(self) -> dict:
        memos, vcrs = mcp_client.batch(self.url, [("list_memos", {"months": 18}), ("list_vcrs", {})], token=self._token(), timeout=90)
        return {"memos": memos or [], "vcrs": vcrs or []}

    def download(self, doc_ref: str) -> dict:
        return mcp_client.call(self.url, "get_attachment", {"doc_ref": doc_ref}, token=self._token(), timeout=90)

    def decide(self, memo_id: str, action: str, comment: str, token: str) -> dict:
        return mcp_client.call(self.url, "memo_workflow_action",
                               {"memo_id": memo_id, "action": action, "comment": comment, "confirmation_token": token},
                               token=self._token(), timeout=90)


class LiveStore:
    """Read-through view over the live systems; writes go to the systems of record, never to local files."""

    def __init__(self, base) -> None:
        self.base = base
        self.erp = ErpSource(load_mapping(config.ERP_MAPPING_FILE), config.ERP_MCP_URL) if config.ERP_MODE == "mcp" else None
        self.memo = MemoSource(config.MEMO_MCP_URL) if config.MEMO_MODE == "mcp" else None
        self._cache: dict[str, tuple[float, dict]] = {}
        self._lock = threading.Lock()
        self._version = 0
        self.path = base.path

    @property
    def live(self) -> bool:
        return True

    def version(self) -> int:
        return self._version

    def invalidate(self) -> None:
        with self._lock:
            self._cache.clear()
            self._version += 1

    def read(self) -> dict:
        key = identity.current().oid
        with self._lock:
            hit = self._cache.get(key)
            if hit and hit[0] > time.time():
                return hit[1]
        state = self._build()
        with self._lock:
            self._cache[key] = (time.time() + SNAPSHOT_SECONDS, state)
            self._version += 1
        return state

    def _build(self) -> dict:
        base = self.base.read()
        state = {"asOf": date.today().isoformat(), "approver": {"name": identity.name(), "upn": identity.upn(), "role": "CTSO"},
                 "fx": base["fx"], "documents": {} if (self.erp and self.memo) else dict(base["documents"])}
        if self.erp:
            erp = self.erp.load()
            state.update({k: erp[k] for k in ("vendors", "purchaseOrders", "invoices", "workItems")})
            state["fx"] = {**state["fx"], **erp["fx"]}
            pending = [i["InvoiceId"] for i in state["invoices"] if i.get("Status") == "In review"]
            for inv_id, atts in self.erp.attachments(pending).items():
                inv = next(i for i in state["invoices"] if i["InvoiceId"] == inv_id)
                inv["Attachments"] = atts
                if self.erp.can_download():
                    self._fetch_documents(state, inv_id, atts, self.erp.download)
        else:
            state.update({k: base[k] for k in ("vendors", "purchaseOrders", "invoices", "workItems")})
        if self.memo:
            memo = self.memo.load()
            state["memos"], state["vcrs"] = memo["memos"], memo["vcrs"]
            for m in state["memos"]:
                if m.get("Status") == "Pending":
                    self._fetch_documents(state, m["MemoId"], m.get("Attachments", []), self.memo.download)
        else:
            state["memos"], state["vcrs"] = base["memos"], base["vcrs"]
        return state

    @staticmethod
    def _fetch_documents(state: dict, owner: str, attachments: list[dict], download) -> None:
        """Download attachments once into the local cache so the document checks can read them."""
        DOC_CACHE.mkdir(parents=True, exist_ok=True)
        for att in attachments:
            ref = att["DocRef"]
            path = DOC_CACHE / f"{_SAFE.sub('_', ref)}-{hashlib.sha256(str(att.get('ETag') or '').encode()).hexdigest()[:8]}.pdf"
            if not path.exists():
                path.write_bytes(base64.b64decode(download(ref)["base64Content"]))
            state["documents"][ref] = {"DocRef": ref, "DocType": att.get("DocType"), "Owner": owner,
                                       "Title": att.get("Title"), "File": path.name, "Path": str(path)}

    # ------------------------------------------------------------ writes (systems of record)
    def memo_decide(self, memo_id: str, action: str, comment: str, token: str, actor: str, today: date) -> dict:
        if not self.memo:
            return self.base.memo_decide(memo_id, action, comment, token, actor, today)
        try:
            return self.memo.decide(memo_id, action, comment, token)
        finally:
            self.invalidate()

    def invoice_action(self, invoice_id: str, action: str, comment: str, token: str, actor: str, today: date) -> dict:
        if not self.erp:
            return self.base.invoice_action(invoice_id, action, comment, token, actor, today)
        try:
            return self.erp.workflow_action(invoice_id, action, comment, token)
        finally:
            self.invalidate()

    def acting_as(self, system: str) -> str:
        live = (system == "memo" and self.memo) or (system == "invoice" and self.erp)
        return "signed-in approver (on-behalf-of)" if live else "demo data (simulated system of record)"

    def update(self, fn):
        raise RuntimeError("Live systems are read through MCP; local updates are not allowed.")

    def reset(self, today: date | None = None) -> dict:
        raise RuntimeError("Demo reset is not available when connected to live systems.")
