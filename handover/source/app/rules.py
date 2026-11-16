"""Admin-configurable rule set: built-in rule settings, custom no-code rules, the CTSO checklist and thresholds.

Built-in rules are code; admins can rename them, change their source, severity and wording, switch them off or remove them.
Custom rules are declarative ("flag when field op value") and evaluated without any code execution.
"""
from __future__ import annotations

import copy
import json
import os
import re
import threading
from datetime import datetime, timezone

from . import audit, config

SEVERITIES = ("blocking", "review", "advisory")
SEVERITY_LABELS = {"blocking": "Blocking - stops approval", "review": "Review - needs a careful look", "advisory": "Advisory - shown as a warning"}
DEFAULT_PARAMS = {"invoiceCtsoMinAed": 10_000, "cfoAboveAed": 100_000, "ceoAboveAed": 500_000, "slaWorkingDays": 2,
                  "noPoApprovers": ["Head of Procurement", "CFO"]}

# Fields custom rules can test, per system: name -> (kind, label)
FIELDS = {
    "invoice": {
        "amountAed": ("number", "Invoice total (AED)"), "netAmount": ("number", "Amount excl. VAT"),
        "currency": ("text", "Currency"), "vendor": ("text", "Vendor"), "description": ("text", "Description"),
        "itemType": ("text", "PO item type"), "milestone": ("text", "Milestone"), "hasPo": ("bool", "PO tagged"),
        "daysAtStage": ("number", "Working days at your gate"), "attachments": ("list", "Attachment types"),
    },
    "memo": {
        "amountAed": ("number", "Memo total (AED)"), "memoType": ("text", "Memo type"), "vendorSelection": ("text", "Vendor selection"),
        "contractType": ("text", "Contract type"), "vendor": ("text", "Vendor"), "itemTypes": ("list", "Item types"),
        "title": ("text", "Title"), "rejectionCount": ("number", "Rejection count"),
        "daysAtStage": ("number", "Working days at your gate"), "attachments": ("list", "Attachment types"),
    },
}
OPS = {
    "number": [">", ">=", "<", "<=", "=", "!="],
    "text": ["=", "!=", "contains", "not contains", "is empty", "is not empty"],
    "list": ["contains", "not contains", "is empty", "is not empty"],
    "bool": ["=", "!="],
}
NO_VALUE_OPS = {"is empty", "is not empty"}
CUSTOM_ID = re.compile(r"^C\d{3}$")
REQ_ID = re.compile(r"^[A-Z][A-Z0-9]{0,5}$")

_lock = threading.Lock()
_cache: dict = {"mtime": None, "cfg": None}


class RuleError(ValueError):
    pass


def _path():
    return config.RUNTIME_DIR / "rules.json"


def defaults() -> dict:
    from . import checks  # built-in catalogue lives with the check code

    rules = {cid: {"enabled": True, "removed": False, "severity": "blocking" if cid in checks.BLOCKING else "review",
                   "title": title, "short": checks.ISSUE_SHORT.get(cid, ""), "citation": cite}
             for cid, (title, _ctype, cite) in checks.CATALOGUE.items()}
    requirements = [{"id": rid, "title": title, "requirement": req, "checks": list(ids)}
                    for rid, title, req, ids in checks.INVOICE_REQUIREMENTS]
    return {"version": 1, "updatedAt": None, "updatedBy": None, "params": copy.deepcopy(DEFAULT_PARAMS),
            "rules": rules, "custom": [], "requirements": requirements}


def get() -> dict:
    """Current configuration (read-only for callers); built-ins added since it was saved get their defaults."""
    path = _path()
    mtime = path.stat().st_mtime_ns if path.exists() else None
    if _cache["cfg"] is not None and _cache["mtime"] == mtime:
        return _cache["cfg"]
    base = defaults()
    if mtime is not None:
        stored = json.loads(path.read_text(encoding="utf-8"))
        base["rules"].update({k: {**base["rules"][k], **v} for k, v in stored.get("rules", {}).items() if k in base["rules"]})
        for key in ("version", "updatedAt", "updatedBy", "custom", "requirements"):
            if key in stored:
                base[key] = stored[key]
        base["params"].update(stored.get("params", {}))
    _cache.update(mtime=mtime, cfg=base)
    return base


def param(name: str):
    return get()["params"][name]


def _save(cfg: dict, actor: str, action: str, detail: dict) -> dict:
    cfg = copy.deepcopy(cfg)
    cfg["version"] = int(cfg.get("version") or 1) + 1
    cfg["updatedAt"] = datetime.now(timezone.utc).isoformat(timespec="seconds")
    cfg["updatedBy"] = actor
    path = _path()
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(".tmp")
    tmp.write_text(json.dumps(cfg, indent=2), encoding="utf-8")
    os.replace(tmp, path)
    _cache["cfg"] = None  # don't rely on timestamp resolution for back-to-back saves
    audit.log("rules_changed", user=actor, action=action, version=cfg["version"], **detail)
    return get()


# ---------------------------------------------------------------- admin operations

def update_builtin(rule_id: str, patch: dict, actor: str) -> dict:
    with _lock:
        cfg = copy.deepcopy(get())
        if rule_id not in cfg["rules"]:
            raise RuleError(f"Unknown built-in rule '{rule_id}'.")
        if "severity" in patch and patch["severity"] not in SEVERITIES:
            raise RuleError("Severity must be blocking, review or advisory.")
        before = {k: cfg["rules"][rule_id].get(k) for k in patch}
        cfg["rules"][rule_id].update(patch)
        return _save(cfg, actor, "update_rule", {"ruleId": rule_id, "before": before, "after": patch})


def _validate_custom(rule: dict) -> dict:
    system = rule["system"]
    fields = FIELDS[system]
    conds = []
    for c in rule["conditions"]:
        if c["field"] not in fields:
            raise RuleError(f"Field '{c['field']}' is not available for {system} rules.")
        kind = fields[c["field"]][0]
        if c["op"] not in OPS[kind]:
            raise RuleError(f"Operator '{c['op']}' does not apply to {fields[c['field']][1]}.")
        value = None if c["op"] in NO_VALUE_OPS else c.get("value")
        if c["op"] not in NO_VALUE_OPS:
            if value is None or str(value).strip() == "":
                raise RuleError(f"A value is required for {fields[c['field']][1]}.")
            if kind == "number":
                try:
                    value = float(str(value).replace(",", ""))
                except ValueError:
                    raise RuleError(f"{fields[c['field']][1]} needs a number.") from None
            elif kind == "bool":
                value = str(value).strip().lower() in ("true", "yes", "1")
            else:
                value = str(value).strip()
        conds.append({"field": c["field"], "op": c["op"], "value": value})
    return {**rule, "conditions": conds}


def create_custom(rule: dict, actor: str) -> dict:
    with _lock:
        cfg = copy.deepcopy(get())
        used = {int(r["id"][1:]) for r in cfg["custom"]}
        rule = _validate_custom({**rule, "id": f"C{max(used, default=0) + 1:03d}"})
        cfg["custom"].append(rule)
        return _save(cfg, actor, "create_custom_rule", {"ruleId": rule["id"], "after": rule})


def update_custom(rule_id: str, rule: dict, actor: str) -> dict:
    with _lock:
        cfg = copy.deepcopy(get())
        idx = next((i for i, r in enumerate(cfg["custom"]) if r["id"] == rule_id), None)
        if idx is None:
            raise RuleError(f"Unknown custom rule '{rule_id}'.")
        before = cfg["custom"][idx]
        cfg["custom"][idx] = _validate_custom({**rule, "id": rule_id})
        _drop_unknown_mappings(cfg)
        return _save(cfg, actor, "update_custom_rule", {"ruleId": rule_id, "before": before, "after": cfg["custom"][idx]})


def delete_custom(rule_id: str, actor: str) -> dict:
    with _lock:
        cfg = copy.deepcopy(get())
        before = next((r for r in cfg["custom"] if r["id"] == rule_id), None)
        if not before:
            raise RuleError(f"Unknown custom rule '{rule_id}'.")
        cfg["custom"] = [r for r in cfg["custom"] if r["id"] != rule_id]
        _drop_unknown_mappings(cfg)
        return _save(cfg, actor, "delete_custom_rule", {"ruleId": rule_id, "before": before})


def _invoice_rule_ids(cfg: dict) -> set[str]:
    return ({k for k in cfg["rules"] if k.startswith("I")} | {r["id"] for r in cfg["custom"] if r["system"] == "invoice"})


def _drop_unknown_mappings(cfg: dict) -> None:
    known = _invoice_rule_ids(cfg)
    for req in cfg["requirements"]:
        req["checks"] = [c for c in req["checks"] if c in known]


def set_requirements(rows: list[dict], actor: str) -> dict:
    with _lock:
        cfg = copy.deepcopy(get())
        known = _invoice_rule_ids(cfg)
        ids = [r["id"] for r in rows]
        if len(set(ids)) != len(ids):
            raise RuleError("Requirement IDs must be unique.")
        for r in rows:
            if not REQ_ID.match(r["id"]):
                raise RuleError(f"Requirement ID '{r['id']}' must be short and upper-case, e.g. R9.")
            unknown = [c for c in r["checks"] if c not in known]
            if unknown:
                raise RuleError(f"{r['id']} maps unknown invoice rule(s): {', '.join(unknown)}.")
        before = cfg["requirements"]
        cfg["requirements"] = rows
        return _save(cfg, actor, "update_requirements", {"before": [r["id"] for r in before], "after": [r["id"] for r in rows]})


def set_params(params: dict, actor: str) -> dict:
    with _lock:
        cfg = copy.deepcopy(get())
        p = {**cfg["params"], **params}
        if not 0 < p["invoiceCtsoMinAed"] < p["cfoAboveAed"] < p["ceoAboveAed"]:
            raise RuleError("Thresholds must increase: CTSO < CFO < CEO.")
        if not 1 <= p["slaWorkingDays"] <= 10:
            raise RuleError("The SLA must be between 1 and 10 working days.")
        if not p["noPoApprovers"]:
            raise RuleError("At least one role must be able to authorise invoices without a PO.")
        before = cfg["params"]
        cfg["params"] = p
        return _save(cfg, actor, "update_thresholds", {"before": before, "after": p})


def restore_defaults(actor: str) -> dict:
    with _lock:
        cfg = defaults()
        cfg["version"] = get().get("version") or 1
        return _save(cfg, actor, "restore_defaults", {})


# ---------------------------------------------------------------- evaluation

def _test(kind: str, actual, op: str, value) -> bool:
    if op == "is empty":
        return actual in (None, "", []) or (isinstance(actual, str) and not actual.strip())
    if op == "is not empty":
        return not _test(kind, actual, "is empty", value)
    if kind == "number":
        a = float(actual or 0)
        return {">": a > value, ">=": a >= value, "<": a < value, "<=": a <= value, "=": a == value, "!=": a != value}[op]
    if kind == "bool":
        return (bool(actual) == value) == (op == "=")
    if kind == "list":
        hit = str(value).lower() in {str(x).lower() for x in actual or []}
        return hit if op == "contains" else not hit
    a, v = str(actual or "").lower(), str(value).lower()
    return {"=": a == v, "!=": a != v, "contains": v in a, "not contains": v not in a}[op]


def _describe(system: str, c: dict, actual=None) -> str:
    label = FIELDS[system][c["field"]][1]
    val = "" if c["op"] in NO_VALUE_OPS else f" {c['value']:,.0f}" if isinstance(c["value"], float) else f" {c['value']}"
    now = "" if actual is None else f" (is {', '.join(actual) if isinstance(actual, list) else f'{actual:,.0f}' if isinstance(actual, (int, float)) and not isinstance(actual, bool) else actual})"
    return f"{label} {c['op']}{val}{now}"


def evaluate_custom(system: str, ctx: dict) -> list[dict]:
    out = []
    for r in get()["custom"]:
        if r["system"] != system or not r.get("enabled", True):
            continue
        tests = [_test(FIELDS[system][c["field"]][0], ctx.get(c["field"]), c["op"], c["value"]) for c in r["conditions"]]
        fired = all(tests) if r.get("match", "all") == "all" else any(tests)
        cond_txt = "; ".join(_describe(system, c, ctx.get(c["field"])) for c in r["conditions"])
        res = {"id": r["id"], "check": r["title"], "type": "Custom rule", "status": "FAIL" if fired else "PASS",
               "evidence": f"Rule triggered: {cond_txt}." if fired else f"Not triggered: {cond_txt}.",
               "citation": r.get("citation") or "Bank policy (custom rule)", "custom": True}
        if fired:
            res["fix"] = r.get("message") or r["title"]
            res["short"] = r.get("short") or r["title"]
        out.append(res)
    return out


def apply(system: str, results: list[dict], ctx: dict) -> list[dict]:
    """Apply admin settings to built-in results, then add custom rules; every result gets a severity."""
    cfg = get()
    out = []
    for c in results + evaluate_custom(system, ctx):
        setting = cfg["rules"].get(c["id"]) if not c.get("custom") else next(r for r in cfg["custom"] if r["id"] == c["id"])
        if setting.get("removed") or not setting.get("enabled", True):
            continue
        c = dict(c)
        if not c.get("custom"):
            c["check"] = setting.get("title") or c["check"]
            c["citation"] = setting.get("citation") or c["citation"]
            # Keep the check's specific wording unless the admin changed the label.
            if c.get("short") and setting.get("short") and setting["short"] != _default_short(c["id"]):
                c["short"] = setting["short"]
        c["severity"] = setting.get("severity", "review")
        if c["severity"] == "advisory" and c["status"] == "FAIL":
            c["status"] = "WARN"
        out.append(c)
    return out


def _default_short(rule_id: str) -> str | None:
    from . import checks

    return checks.ISSUE_SHORT.get(rule_id)


def requirements() -> list[dict]:
    return get()["requirements"]


def catalogue() -> dict:
    """Configuration plus what the admin UI needs to edit it."""
    from . import checks

    cfg = get()
    return {**copy.deepcopy(cfg), "builtinTypes": {cid: ctype for cid, (_t, ctype, _c) in checks.CATALOGUE.items()},
            "defaults": {cid: {"title": t, "citation": c} for cid, (t, _ty, c) in checks.CATALOGUE.items()},
            "fields": {s: {k: {"kind": v[0], "label": v[1]} for k, v in f.items()} for s, f in FIELDS.items()},
            "ops": OPS, "severities": SEVERITY_LABELS}
