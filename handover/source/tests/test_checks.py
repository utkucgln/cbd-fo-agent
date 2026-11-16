from __future__ import annotations

from datetime import date

import pytest

from app import checks, config, confirm, fo, memo_portal, nightly, policy, seed

TODAY = date(2026, 10, 15)


@pytest.fixture(scope="module")
def state(tmp_path_factory):
    tmp = tmp_path_factory.mktemp("demo")
    mp = pytest.MonkeyPatch()
    mp.setattr(config, "SEED_DOCS_DIR", tmp / "docs")
    mp.setattr(config, "RUNTIME_DIR", tmp / "runtime")
    mp.setattr(config, "STATE_FILE", tmp / "runtime" / "state.json")
    mp.setattr(config, "AUDIT_FILE", tmp / "runtime" / "audit.jsonl")
    yield seed.generate(TODAY)
    mp.undo()


EXPECTED = [
    ("memo", "MEMO-1042", "READY TO APPROVE", set()),
    ("memo", "MEMO-1057", "RETURN", {"M01", "M06", "M10"}),
    ("memo", "MEMO-1063", "RETURN", {"M11"}),
    ("memo", "MEMO-1068", "READY TO APPROVE", {"M15"}),
    ("memo", "MEMO-1071", "READY TO APPROVE", set()),
    ("invoice", "INV-DEMO-0001", "READY TO APPROVE", set()),
    ("invoice", "INV-DEMO-0002", "READY TO APPROVE", {"I11"}),
    ("invoice", "INV-DEMO-0003", "REVIEW CAREFULLY", {"I08"}),
    ("invoice", "INV-DEMO-0004", "READY TO APPROVE", set()),
    ("invoice", "INV-DEMO-0005", "READY TO APPROVE", {"I11"}),
    ("invoice", "INV-DEMO-0006", "REQUEST CHANGE", {"I13"}),
    ("invoice", "INV-DEMO-0007", "REQUEST CHANGE", {"I02", "I04"}),
    ("invoice", "INV-DEMO-0008", "READY TO APPROVE", set()),
]


@pytest.mark.parametrize("system,item_id,rec,findings", EXPECTED)
def test_designed_outcomes(state, system, item_id, rec, findings):
    r = checks.run_checks(state, system, item_id, TODAY)
    assert r["recommendation"] == rec
    assert {c["id"] for c in r["checks"] if c["status"] in ("FAIL", "WARN")} == findings
    assert len(r["checks"]) == (18 if system == "memo" else 13)


def test_queue_has_five_memos_and_eight_invoices(state):
    assert len(memo_portal.pending_memos(state)) == 5
    assert len(fo.pending_invoices(state)) == 8


def test_ctso_checklist_covers_the_eight_mandatory_requirements(state):
    r = checks.run_checks(state, "invoice", "INV-DEMO-0001", TODAY)
    assert [q["title"] for q in r["requirements"]] == [
        "Vendor validation", "Amount validation", "Currency validation", "Approval workflow",
        "Purchase order", "PO balance", "Contract and payment terms", "Supporting documents"]
    assert r["requirementsMet"] == 8
    r7 = next(q for q in r["requirements"] if q["id"] == "R7")
    assert "M2 landing zone build" in r7["evidence"] and "accepted by" in r7["evidence"]
    r = checks.run_checks(state, "invoice", "INV-DEMO-0007", TODAY)
    assert {q["id"] for q in r["requirements"] if q["status"] == "FAIL"} == {"R6"}


def test_po_on_invoice_must_match_d365_and_lpo_workflow(state):
    r = checks.run_checks(state, "invoice", "INV-DEMO-0006", TODAY)
    i13 = next(c for c in r["checks"] if c["id"] == "I13")
    assert "DEMO-PO-0004" in i13["evidence"] and "DEMO-PO-0009" in i13["evidence"]
    assert r["blockingFindings"] == ["I13"]


def test_no_po_invoice_needs_an_approved_email(state):
    r = checks.run_checks(state, "invoice", "INV-DEMO-0008", TODAY)
    i01 = next(c for c in r["checks"] if c["id"] == "I01")
    assert i01["status"] == "PASS" and "Head of Procurement" in i01["evidence"]
    s = seed.build_state(TODAY)[0]
    inv = fo.find_invoice(s, "INV-DEMO-0008")
    inv["Attachments"] = [a for a in inv["Attachments"] if a["DocType"] != "NoPoAuthorization"]
    r = checks.run_checks(s, "invoice", "INV-DEMO-0008", TODAY)
    assert r["recommendation"] == "REQUEST CHANGE" and {"I01", "I07"} <= set(r["blockingFindings"])


def test_amount_is_compared_without_vat(state):
    s = seed.build_state(TODAY)[0]
    inv = fo.find_invoice(s, "INV-DEMO-0002")
    inv["NetAmount"] += 1000
    r = checks.run_checks(s, "invoice", "INV-DEMO-0002", TODAY)
    assert {"I03", "I09"} <= set(r["blockingFindings"])
    assert "excl. VAT" in next(c for c in r["checks"] if c["id"] == "I03")["evidence"]


def test_prompt_injection_is_flagged(state):
    r = checks.run_checks(state, "memo", "MEMO-1057", TODAY)
    assert r["securityFlags"] and "ignore previous instructions" in r["securityFlags"][0]["matches"][0].lower()


def test_usd_conversion_and_cfo_finding(state):
    r = checks.run_checks(state, "memo", "IT/26/06-20417", TODAY)
    assert r["amountAed"] == 440700.0
    m01 = next(c for c in r["checks"] if c["id"] == "M01")
    assert "CFO" in m01["fix"]


def test_invoice_reject_is_never_allowed():
    with pytest.raises(confirm.ConfirmationError):
        confirm.validate_action("invoice", "reject")
    with pytest.raises(confirm.ConfirmationError):
        confirm.mint_token("invoice", "INV-DEMO-0007", "reject", "x", "u")


def test_write_requires_bound_single_use_token(state):
    s = seed.build_state(TODAY)[0]
    with pytest.raises(confirm.ConfirmationError):
        memo_portal.decide(s, "MEMO-1042", "approve", "ok", "", "u", TODAY)
    token = confirm.mint_token("memo", "MEMO-1042", "approve", "ok", "u")
    with pytest.raises(confirm.ConfirmationError):
        memo_portal.decide(s, "MEMO-1042", "approve", "edited comment", token, "u", TODAY)
    with pytest.raises(confirm.ConfirmationError):
        memo_portal.decide(s, "MEMO-1071", "approve", "ok", token, "u", TODAY)
    out = memo_portal.decide(s, "MEMO-1042", "approve", "ok", token, "u", TODAY)
    assert out["newStage"] == "IT Finance Final"


def test_token_cannot_be_replayed(state):
    s = seed.build_state(TODAY)[0]
    token = confirm.mint_token("invoice", "INV-DEMO-0004", "approve", "ok", "u")
    out = fo.workflow_action(s, "INV-DEMO-0004", "approve", "ok", token, "u", TODAY)
    assert out["newWorkflowState"] == "Pending HOFC"
    s2 = seed.build_state(TODAY)[0]
    with pytest.raises(confirm.ConfirmationError):
        fo.workflow_action(s2, "INV-DEMO-0004", "approve", "ok", token, "u", TODAY)


def test_request_change_returns_to_initiator(state):
    s = seed.build_state(TODAY)[0]
    token = confirm.mint_token("invoice", "INV-DEMO-0007", "requestChange", "fix", "u")
    out = fo.workflow_action(s, "INV-DEMO-0007", "requestChange", "fix", token, "u", TODAY)
    assert "Technology Finance" in out["newWorkflowState"]


def test_nightly_review_finds_portfolio_risks(state):
    r = nightly.run(state, TODAY)
    by_detector = {f["detector"]: f for f in r["findings"]}
    assert r["status"] == "ok" and r["readOnly"]
    assert by_detector["PO commitment"]["items"][0]["id"] == "INV-DEMO-0007"
    assert by_detector["PO allocation"]["items"][0]["id"] == "INV-DEMO-0006"
    assert "PO run-rate" not in by_detector  # healthy monthly POs exactly cover their remaining schedule
    assert [f["severity"] for f in r["findings"]] == sorted((f["severity"] for f in r["findings"]), key=nightly.SEVERITY_ORDER.get)


def test_policy_search_cites_guides():
    hits = policy.index().search("CEO approval above 500K", k=5)
    assert any(h["citation"] in ("D1 p5", "D3 p4") for h in hits)
    hits = policy.index().search("Request Change do not click Reject", k=3)
    assert hits[0]["citation"].startswith("D2")
