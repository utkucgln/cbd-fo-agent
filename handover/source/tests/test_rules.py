from __future__ import annotations

from datetime import date

import pytest
from fastapi.testclient import TestClient

from app import checks, config, rules, seed

TODAY = date(2026, 10, 15)
ADMIN = "test-admin"


@pytest.fixture(scope="module")
def state(tmp_path_factory):
    tmp = tmp_path_factory.mktemp("rules")
    mp = pytest.MonkeyPatch()
    mp.setattr(config, "SEED_DOCS_DIR", tmp / "docs")
    mp.setattr(config, "RUNTIME_DIR", tmp / "runtime")
    mp.setattr(config, "STATE_FILE", tmp / "runtime" / "state.json")
    mp.setattr(config, "AUDIT_FILE", tmp / "runtime" / "audit.jsonl")
    yield seed.generate(TODAY)
    mp.undo()


@pytest.fixture(autouse=True)
def default_rules(state):
    yield
    (config.RUNTIME_DIR / "rules.json").unlink(missing_ok=True)


def run(state, item_id, system="invoice"):
    return checks.run_checks(state, system, item_id, TODAY)


def flags(r):
    return {c["id"] for c in r["checks"] if c["status"] in ("FAIL", "WARN")}


def test_defaults_expose_every_builtin_rule_and_the_eight_requirements():
    cfg = rules.get()
    assert len(cfg["rules"]) == 31 and cfg["custom"] == []
    assert cfg["rules"]["I13"]["severity"] == "blocking" and cfg["rules"]["I11"]["severity"] == "review"
    assert [q["id"] for q in cfg["requirements"]] == [f"R{i}" for i in range(1, 9)]


def test_advisory_severity_turns_a_blocking_failure_into_a_warning(state):
    assert run(state, "INV-DEMO-0006")["recommendation"] == "REQUEST CHANGE"
    rules.update_builtin("I13", {"severity": "advisory"}, ADMIN)
    r = run(state, "INV-DEMO-0006")
    i13 = next(c for c in r["checks"] if c["id"] == "I13")
    assert i13["status"] == "WARN" and r["recommendation"] == "READY TO APPROVE"
    assert next(q for q in r["requirements"] if q["id"] == "R5")["status"] == "WARN"


def test_review_severity_needs_a_careful_look_instead_of_a_return(state):
    rules.update_builtin("I13", {"severity": "review"}, ADMIN)
    r = run(state, "INV-DEMO-0006")
    assert r["recommendation"] == "REVIEW CAREFULLY" and r["blockingFindings"] == []


def test_switched_off_and_removed_rules_do_not_run(state):
    rules.update_builtin("I11", {"enabled": False}, ADMIN)
    rules.update_builtin("I13", {"removed": True}, ADMIN)
    r = run(state, "INV-DEMO-0002")
    assert "I11" not in {c["id"] for c in r["checks"]} and len(r["checks"]) == 11
    assert run(state, "INV-DEMO-0006")["recommendation"] == "READY TO APPROVE"


def test_renamed_rule_and_flag_label_show_in_the_brief(state):
    rules.update_builtin("I11", {"title": "Two-day CTSO turnaround", "short": "Overdue at CTSO"}, ADMIN)
    r = run(state, "INV-DEMO-0002")
    assert next(c for c in r["checks"] if c["id"] == "I11")["check"] == "Two-day CTSO turnaround"
    assert r["issues"][0]["short"] == "Overdue at CTSO"


def test_custom_rule_flags_matching_items_only(state):
    rules.create_custom({"system": "invoice", "title": "Large invoices need CFO pre-review", "short": "Above AED 50K - CFO pre-review",
                         "message": "Send to the CFO office for pre-review.", "citation": "", "severity": "review", "enabled": True,
                         "match": "all", "conditions": [{"field": "amountAed", "op": ">=", "value": "50000"},
                                                        {"field": "hasPo", "op": "=", "value": True}]}, ADMIN)
    cfg = rules.get()
    assert cfg["custom"][0]["id"] == "C001" and cfg["custom"][0]["conditions"][0]["value"] == 50000.0
    fired = {i: run(state, i) for i in (f"INV-DEMO-000{n}" for n in range(1, 9))}
    hits = {i for i, r in fired.items() if "C001" in flags(r)}
    assert hits and all(fired[i]["amountAed"] >= 50000 for i in hits)
    assert "INV-DEMO-0008" not in hits  # no PO
    big = fired[sorted(hits)[0]]
    c = next(c for c in big["checks"] if c["id"] == "C001")
    assert c["status"] == "FAIL" and c["fix"] == "Send to the CFO office for pre-review." and big["recommendation"] != "READY TO APPROVE"
    assert any(i["short"] == "Above AED 50K - CFO pre-review" for i in big["issues"])


def test_custom_memo_rule_with_list_and_text_conditions(state):
    rules.create_custom({"system": "memo", "title": "Single-source memos", "short": "Single source", "message": "", "citation": "",
                         "severity": "advisory", "enabled": True, "match": "any",
                         "conditions": [{"field": "vendorSelection", "op": "contains", "value": "single"}]}, ADMIN)
    results = [run(state, m, "memo") for m in ("MEMO-1042", "MEMO-1057", "MEMO-1063", "MEMO-1068", "MEMO-1071")]
    for r in results:
        c = next(c for c in r["checks"] if c["id"] == "C001")
        assert c["status"] in ("WARN", "PASS")  # advisory never fails


def test_deleting_a_custom_rule_removes_it_from_the_checklist(state):
    rules.create_custom({"system": "invoice", "title": "Any invoice", "short": "x", "message": "", "citation": "", "severity": "review",
                         "enabled": True, "match": "all", "conditions": [{"field": "amountAed", "op": ">", "value": 0}]}, ADMIN)
    reqs = rules.requirements() + [{"id": "R9", "title": "Bank extra", "requirement": "Custom control", "checks": ["C001"]}]
    rules.set_requirements(reqs, ADMIN)
    r = run(state, "INV-DEMO-0001")
    assert r["requirements"][-1]["id"] == "R9" and r["requirements"][-1]["status"] == "WARN"
    rules.delete_custom("C001", ADMIN)
    assert rules.requirements()[-1]["checks"] == []


def test_thresholds_drive_sla_and_routing(state):
    assert "I11" in flags(run(state, "INV-DEMO-0002"))
    rules.set_params({"slaWorkingDays": 10}, ADMIN)
    assert "I11" not in flags(run(state, "INV-DEMO-0002"))
    rules.set_params({"slaWorkingDays": 2, "invoiceCtsoMinAed": 90_000}, ADMIN)
    small = [r for r in (run(state, f"INV-DEMO-000{n}") for n in range(1, 9)) if r["amountAed"] < 90_000]
    assert small and all(next(c for c in r["checks"] if c["id"] == "I08")["status"] == "FAIL" for r in small)


@pytest.mark.parametrize("call", [
    lambda: rules.set_params({"cfoAboveAed": 5_000}, ADMIN),
    lambda: rules.update_builtin("I99", {"enabled": False}, ADMIN),
    lambda: rules.create_custom({"system": "invoice", "title": "Bad", "conditions": [{"field": "memoType", "op": "=", "value": "x"}]}, ADMIN),
    lambda: rules.create_custom({"system": "invoice", "title": "Bad", "conditions": [{"field": "vendor", "op": ">", "value": "x"}]}, ADMIN),
    lambda: rules.create_custom({"system": "invoice", "title": "Bad", "conditions": [{"field": "amountAed", "op": ">", "value": "lots"}]}, ADMIN),
    lambda: rules.set_requirements([{"id": "R1", "title": "x", "requirement": "x", "checks": ["M01"]}], ADMIN),
])
def test_invalid_changes_are_rejected(call):
    with pytest.raises(rules.RuleError):
        call()


def test_admin_api_requires_the_admin_key(state, monkeypatch):
    from app import main

    monkeypatch.setattr(config, "DEMO_ACCESS_KEY", "")
    monkeypatch.setattr(config, "DEMO_ADMIN_KEY", "correct-horse")
    client = TestClient(main.app)
    view = client.get("/api/admin/rules").json()
    assert view["canEdit"] is False and len(view["rules"]) == 31
    assert client.put("/api/admin/params", json={**view["params"], "slaWorkingDays": 5}).status_code == 403
    assert client.post("/api/admin/login", json={"key": "wrong"}).status_code == 401
    assert client.post("/api/admin/login", json={"key": "correct-horse"}).status_code == 200
    out = client.put("/api/admin/params", json={**view["params"], "slaWorkingDays": 5})
    assert out.status_code == 200 and out.json()["params"]["slaWorkingDays"] == 5 and out.json()["canEdit"] is True
    bad = client.post("/api/admin/custom-rules", json={"system": "invoice", "title": "x" * 3, "conditions": [{"field": "__class__", "op": "=", "value": "x"}]})
    assert bad.status_code == 400
    assert client.post("/api/admin/restore-defaults").json()["params"]["slaWorkingDays"] == 2
