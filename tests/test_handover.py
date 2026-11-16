"""Production-path tests: live connectors over the MCP contracts, Entra ID roles, Foundry IQ / Work IQ parsing."""
from __future__ import annotations

import time
from datetime import date

import anyio
import jwt
import pytest
from cryptography.hazmat.primitives.asymmetric import rsa
from fastapi.testclient import TestClient

from app import auth, checks, config, fo, identity, live, memo_portal, policy, seed, services, workiq
from app.store import Store

TODAY = date(2026, 10, 15)
TENANT = "11111111-1111-1111-1111-111111111111"
CLIENT = "22222222-2222-2222-2222-222222222222"


@pytest.fixture()
def env(tmp_path, monkeypatch):
    for name, value in {"SEED_DOCS_DIR": tmp_path / "docs", "RUNTIME_DIR": tmp_path / "runtime",
                        "STATE_FILE": tmp_path / "runtime" / "state.json", "AUDIT_FILE": tmp_path / "runtime" / "audit.jsonl",
                        "NIGHTLY_FILE": tmp_path / "runtime" / "nightly.json"}.items():
        monkeypatch.setattr(config, name, value)
    seed.generate(TODAY)
    mock = Store(config.STATE_FILE)
    from app import fo_mcp_server, memo_mcp_server
    monkeypatch.setattr(fo_mcp_server, "store", mock)
    monkeypatch.setattr(memo_mcp_server, "_mock", mock)
    monkeypatch.setattr(live, "DOC_CACHE", tmp_path / "doc-cache")
    monkeypatch.setattr(services, "today", lambda: TODAY)
    monkeypatch.setattr(config, "ERP_MODE", "mcp")
    monkeypatch.setattr(config, "MEMO_MODE", "mcp")
    monkeypatch.setattr(config, "ERP_RESOURCE", "")
    monkeypatch.setattr(config, "MEMO_MCP_SCOPE", "")
    ls = live.LiveStore(mock)
    ls.erp.url, ls.memo.url = fo_mcp_server.mcp, memo_mcp_server.mcp  # in-process MCP servers
    return mock, ls


def _pending(state):
    return ({m["MemoId"] for m in memo_portal.pending_memos(state)}, {i["InvoiceId"] for i in fo.pending_invoices(state)})


def test_live_snapshot_over_mcp_matches_the_systems_of_record(env):
    mock, ls = env
    snap, base = ls.read(), mock.read()
    assert _pending(snap) == _pending(base) and all(_pending(base))
    for system, ids in zip(("memo", "invoice"), _pending(base)):
        for item_id in ids:
            a, b = checks.run_checks(snap, system, item_id, TODAY), checks.run_checks(base, system, item_id, TODAY)
            assert a["recommendation"] == b["recommendation"], item_id
            assert {c["id"]: c["status"] for c in a["checks"]} == {c["id"]: c["status"] for c in b["checks"]}, item_id


def test_decisions_are_executed_through_the_mcp_write_tools(env, monkeypatch):
    mock, ls = env
    monkeypatch.setattr(services, "store", ls)
    q = {r["id"]: r for r in services.list_pending_items()["items"]}
    memo = next(r for r in q.values() if r["system"] == "memo" and r["recommendation"] == "READY TO APPROVE")
    inv = next(r for r in q.values() if r["system"] == "invoice" and r["recommendation"] == "REQUEST CHANGE")
    req = services.request_confirmation([{"system": "memo", "itemId": memo["id"], "action": "approve"},
                                         {"system": "invoice", "itemId": inv["id"], "action": "requestChange"}], None, "test")
    out = services.execute_confirmation(req["confirmationId"])
    assert [r["status"] for r in out["results"]] == ["done", "done"], out
    state = mock.read()
    assert memo_portal.find_memo(state, memo["id"])["CurrentStage"] != "CTSO"
    assert fo.current_step(state, inv["id"]) is None or fo.current_step(state, inv["id"])["Step"] != "CTSO"
    assert ls.acting_as("memo") == "signed-in approver (on-behalf-of)"


def test_memo_mcp_rejects_a_forged_confirmation_token(env):
    from app import mcp_client, memo_mcp_server
    mock, _ = env
    memo_id = next(iter(_pending(mock.read())[0]))
    with pytest.raises(mcp_client.McpError, match="signature|token"):
        mcp_client.call(memo_mcp_server.mcp, "memo_workflow_action",
                        {"memo_id": memo_id, "action": "approve", "comment": "ok", "confirmation_token": "forged.sig"})


def test_odata_filter_and_placeholders():
    assert live.odata_filter({"Status": "In review", "Top": 3, "Open": True}) == "Status eq 'In review' and Top eq 3 and Open eq true"
    assert live.odata_filter({"Name": "O'Brien"}) == "Name eq 'O''Brien'"
    assert live._fill({"f": "{filters}", "q": "Ref eq '{invoiceId}'"}, {"filters": {"a": 1}, "invoiceId": "INV-1"}) == \
        {"f": {"a": 1}, "q": "Ref eq 'INV-1'"}
    assert live.map_row({"A": 1, "B": 2}, {"x": "A", "y": {"z": "B"}, "k": 5}) == {"x": 1, "y": {"z": 2}, "k": 5}


# ---------------------------------------------------------------- Entra ID

@pytest.fixture()
def entra(monkeypatch):
    key = rsa.generate_private_key(public_exponent=65537, key_size=2048)

    class Jwks:
        def get_signing_key_from_jwt(self, _):
            return type("K", (), {"key": key.public_key()})()

    monkeypatch.setattr(auth, "_jwks", lambda: Jwks())
    for name, value in {"AUTH_MODE": "entra", "ENTRA_TENANT_ID": TENANT, "ENTRA_CLIENT_ID": CLIENT,
                        "ENTRA_APP_ID_URI": f"api://approvals.example.com/{CLIENT}", "ENTRA_GROUP_APPROVERS": ["grp-approvers"]}.items():
        monkeypatch.setattr(config, name, value)

    def token(roles=(), groups=(), scp="access_as_user", tid=TENANT, aud=f"api://approvals.example.com/{CLIENT}", oid="u1"):
        now = int(time.time())
        claims = {"iss": f"https://login.microsoftonline.com/{tid}/v2.0", "tid": tid, "aud": aud, "iat": now, "nbf": now,
                  "exp": now + 3600, "oid": oid, "preferred_username": f"{oid}@cbd.example", "name": f"User {oid}",
                  "scp": scp, "roles": list(roles), "groups": list(groups)}
        return jwt.encode(claims, key, algorithm="RS256")

    return token


def test_entra_token_maps_app_roles_and_security_groups(entra):
    viewer = auth.user_from_token(entra(roles=["Approvals.User"]))
    assert viewer.roles == {identity.ROLE_USER} and not viewer.is_approver and viewer.assertion
    approver = auth.user_from_token(entra(groups=["grp-approvers"]))
    assert approver.is_approver and identity.ROLE_USER in approver.roles
    admin = auth.user_from_token(entra(roles=["Approvals.Admin"]))
    assert admin.is_admin and not admin.is_approver


@pytest.mark.parametrize("kwargs, message", [
    ({"roles": []}, "not assigned"),
    ({"roles": ["Approvals.User"], "tid": "33333333-3333-3333-3333-333333333333"}, "tenant"),
    ({"roles": ["Approvals.User"], "aud": "api://someone-else"}, "Invalid token"),
    ({"roles": ["Approvals.User"], "scp": "User.Read"}, "delegated scope"),
])
def test_entra_rejects_unassigned_or_foreign_tokens(entra, kwargs, message):
    with pytest.raises(auth.AuthError, match=message):
        auth.user_from_token(entra(**kwargs))


def test_api_enforces_roles_with_teams_sso(entra, env, monkeypatch):
    from app.main import app
    _, ls = env
    monkeypatch.setattr(services, "store", ls)
    client = TestClient(app, base_url="https://approvals.example.com")
    assert client.get("/api/inbox").status_code == 401
    viewer = {"Authorization": f"Bearer {entra(roles=['Approvals.User'], oid='viewer')}"}
    assert client.get("/api/inbox", headers=viewer).status_code == 200
    item = client.get("/api/inbox", headers=viewer).json()["items"][0]
    body = {"items": [{"system": item["system"], "itemId": item["id"], "action": "approve"}]}
    assert client.post("/api/confirmations", json=body, headers=viewer).status_code == 403
    assert client.get("/api/audit", headers=viewer).status_code == 403
    assert client.put("/api/admin/params", json={}, headers=viewer).status_code in (403, 422)

    approver = {"Authorization": f"Bearer {entra(roles=['Approvals.Approver'], oid='ctso')}"}
    r = client.post("/api/confirmations", json=body, headers=approver)
    assert r.status_code == 200, r.text
    # Another approver cannot execute a card prepared for someone else.
    other = {"Authorization": f"Bearer {entra(roles=['Approvals.Approver'], oid='other')}"}
    assert client.post(f"/api/confirmations/{r.json()['confirmationId']}/confirm", json={}, headers=other).status_code == 400

    s = client.post("/api/auth/teams", headers=approver)
    assert s.status_code == 200 and "partitioned" in s.headers["set-cookie"].lower() and "samesite=none" in s.headers["set-cookie"].lower()
    assert client.get("/api/health").json()["upn"] == "ctso@cbd.example"
    assert "frame-ancestors" in s.headers["content-security-policy"]


# ---------------------------------------------------------------- Azure OpenAI, Foundry IQ, Work IQ, nightly job

def test_openai_auth_is_configurable(monkeypatch):
    from app import azure_auth
    monkeypatch.setattr(config, "AZURE_OPENAI_ENDPOINT", "https://citadel.example.com")
    monkeypatch.setattr(config, "AZURE_OPENAI_AUTH", "api-key")
    monkeypatch.setattr(config, "AZURE_OPENAI_API_KEY", "contract-key")
    assert azure_auth.openai_client().api_key == "contract-key"
    monkeypatch.setattr(config, "AZURE_REALTIME_AUTH", "api-key")
    monkeypatch.setattr(config, "AZURE_REALTIME_API_KEY", "rt-key")
    assert azure_auth.realtime_headers() == {"api-key": "rt-key"}
    monkeypatch.setattr(config, "AZURE_OPENAI_API_KEY", "")
    with pytest.raises(RuntimeError, match="AZURE_OPENAI_API_KEY"):
        azure_auth.openai_client()


def test_foundry_iq_references_become_cited_passages():
    payload = {"references": [
        {"type": "searchIndex", "id": "1", "rerankerScore": 1.2, "sourceData": {"citation": "D2 p3", "guide": "Invoice guide", "page": 3, "content": "CTSO SLA"}},
        {"type": "searchIndex", "id": "0", "rerankerScore": 2.9, "sourceData": {"citation": "D1 p5", "guide": "Memo guide", "page": 5, "content": "DoA route"}},
    ]}
    out = policy.passages_from_retrieve(payload, 5)
    assert [p["citation"] for p in out] == ["D1 p5", "D2 p3"] and out[0]["text"] == "DoA route"
    docs = policy.documents()
    assert len({d["id"] for d in docs}) == len(docs) and any(d["id"] == "CAT-M01" for d in docs)


def test_work_iq_retrieval_hits_become_signals():
    ctx = workiq.to_context({"markdown": "Litware sent a corrected SOW [^h1].\nMore", "stoppedReason": "completed", "retrievalHits": [
        {"id": "h1", "entityType": "message", "webUrl": "https://outlook/1",
         "resourceMetadata": {"message": {"title": "Revised SOW v2", "authorName": "Litware", "occurrenceTime": "2026-10-14T16:40:00Z"}}}]})
    assert ctx["insight"] == "Litware sent a corrected SOW ." and ctx["signals"][0]["kind"] == "email"
    assert ctx["signals"][0]["app"] == "Outlook" and ctx["source"] == "Work IQ"


def test_nightly_job_stores_a_read_only_run(env, monkeypatch):
    from app import nightly, store as store_module
    mock, _ = env
    monkeypatch.setattr(store_module, "store", mock)
    monkeypatch.setattr(config, "NIGHTLY_LLM_SUMMARY", False)
    out = nightly.run_job(TODAY)
    assert out["mode"] == "scheduled" and out["readOnly"] and out["findings"]
    assert nightly.latest()["findings"] == out["findings"]
    assert identity.current().oid == "demo"  # the service identity does not leak out of the job


def test_memo_mcp_verifier_accepts_delegated_and_app_tokens(entra, monkeypatch):
    from app import memo_mcp_server
    monkeypatch.setattr(config, "MEMO_MCP_CLIENT_ID", "memo-app")
    v = memo_mcp_server.EntraVerifier()
    ok = anyio.run(v.verify_token, entra(scp="Memos.ReadWrite", aud="api://memo-app"))
    assert ok and "Memos.ReadWrite" in ok.scopes
    app_only = anyio.run(v.verify_token, entra(scp="", roles=["Memos.Read.All"], aud="memo-app"))
    assert app_only and "Memos.Read.All" in app_only.scopes
    assert anyio.run(v.verify_token, entra(scp="User.Read", aud="api://memo-app")) is None
