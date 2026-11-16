"""Web app: REST API + static UI (cockpit and the Teams tab), the CTSO approvals agent and voice."""
from __future__ import annotations

from contextlib import asynccontextmanager
from typing import Annotated, Literal
from urllib.parse import quote

from fastapi import Depends, FastAPI, HTTPException, Request
from fastapi.responses import FileResponse, JSONResponse, RedirectResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field

from . import access, audit, auth, config, confirm, identity, mcp_client, policy, realtime, rules, services
from .agent import AgentNotConfigured, agent


@asynccontextmanager
async def lifespan(_: FastAPI):
    if not services.store.live:
        services.list_pending_items()  # seeds state on first run
    policy.index()
    if config.AZURE_REALTIME_ENDPOINT and not auth.enabled():
        # Azure CLI token acquisition is slow; warm it so the first voice session connects quickly.
        realtime.prepare_in_background()
    yield


app = FastAPI(title="CTSO Approvals Agent", lifespan=lifespan, docs_url=None, redoc_url=None, openapi_url=None)
app.mount("/static", StaticFiles(directory=config.WEB_DIR), name="static")


@app.middleware("http")
async def revalidate_static(request, call_next):
    response = await call_next(request)
    # Browsers otherwise cache UI files heuristically and show stale screens after an update.
    if request.url.path == "/" or request.url.path in ("/teams",) or request.url.path.startswith("/static/"):
        response.headers["Cache-Control"] = "no-cache"
    return response


PUBLIC_PATHS = {"/login", "/api/login", "/healthz", "/auth/login", "/auth/callback", "/api/auth/teams", "/api/auth/config"}


def _request_user(request: Request) -> identity.User | None:
    if auth.enabled():
        return auth.session_user(request.cookies.get(auth.SESSION_COOKIE)) or auth.bearer_user(request.headers.get("authorization"))
    if not access.enabled() or access.valid_session(request.cookies.get(access.COOKIE)):
        return identity.demo_user()
    return None


@app.middleware("http")
async def require_sign_in(request: Request, call_next):
    path = request.url.path
    user = None if path.startswith("/static/") else _request_user(request)
    # With Entra ID the HTML shell is public (it holds no data); its scripts sign in with Teams SSO or a redirect.
    shell = auth.enabled() and not path.startswith("/api/")
    token = identity.set_current(user)
    try:
        if user or path in PUBLIC_PATHS or path.startswith("/static/") or shell:
            response = await call_next(request)
        elif path.startswith("/api/"):
            response = JSONResponse({"detail": "Sign-in required."}, status_code=401)
        else:
            target = path + (f"?{request.url.query}" if request.url.query else "")
            response = RedirectResponse(f"/login?next={quote(target, safe='')}", status_code=303)
    finally:
        identity.reset(token)
    response.headers.setdefault("X-Content-Type-Options", "nosniff")
    # Framing: same origin for the demo; Teams, Microsoft 365 and Outlook hosts when deployed as a Teams tab.
    response.headers.setdefault("Content-Security-Policy", f"frame-ancestors {config.FRAME_ANCESTORS}")
    if config.FRAME_ANCESTORS == "'self'":
        response.headers.setdefault("X-Frame-Options", "SAMEORIGIN")
    response.headers.setdefault("Referrer-Policy", "same-origin")
    response.headers.setdefault("Permissions-Policy", "microphone=(self), camera=()")
    if request.headers.get("x-forwarded-proto", request.url.scheme) == "https":
        response.headers.setdefault("Strict-Transport-Security", "max-age=31536000; includeSubDomains")
    return response


def _secure(request: Request) -> bool:
    return request.headers.get("x-forwarded-proto", request.url.scheme) == "https"


def require_approver() -> identity.User:
    user = identity.current()
    if not user.is_approver:
        raise HTTPException(status_code=403, detail="Only members of the approvers group can sign decisions.")
    return user


class LoginIn(BaseModel):
    key: str = Field(min_length=1, max_length=200)
    next: str | None = Field(default=None, max_length=500)


class ChatIn(BaseModel):
    sessionId: str = Field(min_length=1, max_length=64)
    message: str = Field(min_length=1, max_length=4000)
    channel: Literal["web", "teams"] = "web"


class ConfirmItem(BaseModel):
    system: str
    itemId: str
    action: str
    comment: str = ""


class ConfirmationIn(BaseModel):
    items: list[ConfirmItem] = Field(min_length=1, max_length=20)
    sessionId: str | None = None


class ExecuteIn(BaseModel):
    comments: dict[str, str] = {}


class RealtimeSessionIn(BaseModel):
    sdp: str = Field(min_length=10, max_length=20000)


class RealtimeToolIn(BaseModel):
    sessionId: str = Field(min_length=1, max_length=64)
    name: str = Field(min_length=1, max_length=64)
    arguments: str = Field(default="{}", max_length=20000)


def _bad_request(e: Exception) -> HTTPException:
    return HTTPException(status_code=400, detail=str(e))


@app.exception_handler(mcp_client.McpError)
@app.exception_handler(auth.AuthError)
async def connector_error(request: Request, exc: Exception):
    # Live systems unavailable or the user's token could not be exchanged: report it instead of a generic 500.
    audit.log("connector_error", path=request.url.path, error=type(exc).__name__, detail=str(exc)[:300])
    return JSONResponse({"detail": f"A connected system did not respond: {str(exc)[:300]}"}, status_code=502)


@app.get("/")
def index():
    return FileResponse(config.WEB_DIR / "cockpit.html")


@app.get("/login")
def login_page(next: str | None = None):
    if auth.enabled():
        return RedirectResponse(f"/auth/login?next={quote(access.safe_next(next), safe='')}", status_code=303)
    return FileResponse(config.WEB_DIR / "login.html", headers={"Cache-Control": "no-store"})


@app.post("/api/login")
def login(body: LoginIn, request: Request):
    client = request.client.host if request.client else "unknown"
    if access.rate_limited(client):
        audit.log("access_denied", ip=client, reason="rate limited")
        raise HTTPException(status_code=429, detail="Too many attempts. Try again in a few minutes.")
    if not access.enabled() or not access.check_key(body.key):
        access.record_failure(client)
        audit.log("access_denied", ip=client, reason="invalid key")
        raise HTTPException(status_code=401, detail="That access key is not valid.")
    audit.log("access_granted", ip=client)
    secure = request.headers.get("x-forwarded-proto", request.url.scheme) == "https"
    response = JSONResponse({"ok": True, "next": access.safe_next(body.next)})
    response.set_cookie(access.COOKIE, access.issue_session(), max_age=access.TTL_SECONDS, httponly=True,
                        secure=secure, samesite="lax", path="/")
    return response


@app.post("/api/logout")
def logout(request: Request):
    response = JSONResponse({"ok": True, "signOutUrl": f"https://login.microsoftonline.com/{config.ENTRA_TENANT_ID}/oauth2/v2.0/logout"
                             if auth.enabled() else None})
    if auth.enabled():
        auth.end_session(request.cookies.get(auth.SESSION_COOKIE))
        response.delete_cookie(auth.SESSION_COOKIE, path="/", secure=True, samesite="none")
    response.delete_cookie(access.COOKIE, path="/")
    return response


# ---------------------------------------------------------------- Microsoft Entra ID sign-in (AUTH_MODE=entra)

def _session_response(user: identity.User, body: dict | None = None, redirect: str | None = None):
    sid, ttl = auth.create_session(user)
    response = RedirectResponse(redirect, status_code=303) if redirect else JSONResponse(body or {})
    # SameSite=None + Partitioned so the session also works inside the Teams iframe (third-party context).
    response.set_cookie(auth.SESSION_COOKIE, sid, max_age=ttl, httponly=True, secure=True, samesite="none", path="/")
    # Starlette only writes the Partitioned attribute on Python 3.14+, so append it to the header directly.
    response.raw_headers = [(k, v + b"; Partitioned" if k == b"set-cookie" and v.startswith(auth.SESSION_COOKIE.encode() + b"=") else v)
                            for k, v in response.raw_headers]
    audit.log("signed_in", user=user.upn, roles=sorted(user.roles))
    return response


@app.get("/api/auth/config")
def auth_config():
    return {"mode": config.AUTH_MODE, "clientId": config.ENTRA_CLIENT_ID or None, "tenantId": config.ENTRA_TENANT_ID or None}


@app.post("/api/auth/teams")
def auth_teams(request: Request):
    """Teams SSO: exchange the TeamsJS getAuthToken() token for a session."""
    if not auth.enabled():
        raise HTTPException(status_code=404, detail="Entra ID sign-in is not enabled.")
    header = request.headers.get("authorization", "")
    if not header.lower().startswith("bearer "):
        raise HTTPException(status_code=401, detail="Missing Teams SSO token.")
    try:
        user = auth.user_from_token(header[7:].strip())
    except auth.AuthError as e:
        audit.log("access_denied", reason=str(e)[:200], channel="teams")
        raise HTTPException(status_code=403, detail=str(e))
    return _session_response(user, {"ok": True, "name": user.name, "roles": sorted(user.roles)})


@app.get("/auth/login")
def auth_login(request: Request, next: str | None = None):
    if not auth.enabled():
        return RedirectResponse("/login", status_code=303)
    url, state = auth.start_login(access.safe_next(next))
    response = RedirectResponse(url, status_code=303)
    response.set_cookie("approvals_auth_state", state, max_age=600, httponly=True, secure=_secure(request), samesite="lax", path="/auth")
    return response


@app.get("/auth/callback")
def auth_callback(request: Request):
    try:
        user, next_path = auth.finish_login(dict(request.query_params), request.cookies.get("approvals_auth_state"))
    except auth.AuthError as e:
        audit.log("access_denied", reason=str(e)[:200], channel="web")
        return JSONResponse({"detail": str(e)}, status_code=403)
    response = _session_response(user, redirect=access.safe_next(next_path))
    response.delete_cookie("approvals_auth_state", path="/auth")
    return response


@app.get("/healthz")
def healthz():
    return {"status": "ok"}


@app.get("/teams")
def teams():
    return FileResponse(config.WEB_DIR / "teams.html")


@app.get("/api/health")
def health():
    user = identity.current()
    return {"status": "ok", "model": config.AZURE_OPENAI_DEPLOYMENT, "agentConfigured": bool(config.AZURE_OPENAI_ENDPOINT),
            "approver": user.name, "upn": user.upn, "roles": sorted(user.roles), "authMode": config.AUTH_MODE,
            "live": services.store.live, "connectors": {"erp": config.ERP_MODE, "memo": config.MEMO_MODE,
                                                      "workIq": config.WORKIQ_MODE, "knowledge": config.KNOWLEDGE_MODE}}


@app.get("/api/inbox")
def inbox(system: str = "all"):
    return services.list_pending_items(system)


@app.get("/api/nightly")
def nightly_review():
    """Latest nightly review (scheduled job), or an on-demand read-only run."""
    return services.nightly_review()


@app.get("/api/digest")
def digest():
    return services.digest()


@app.get("/api/items/{system}/{item_id}")
def item(system: str, item_id: str):
    try:
        detail = services.get_memo(item_id) if system == "memo" else services.get_invoice(item_id)
        return {"detail": detail, "checks": services.run_checks(system, item_id),
                "draft": services.draft_decision_comment(system, item_id),
                "work": services.get_work_context(system, item_id)}
    except ValueError as e:
        raise HTTPException(status_code=404, detail=str(e))


@app.get("/api/documents/{doc_ref}")
def document(doc_ref: str):
    path = services.doc_file(doc_ref)
    if not path:
        raise HTTPException(status_code=404, detail="Document not found")
    return FileResponse(path, media_type="application/pdf", filename=path.name, content_disposition_type="inline")


@app.get("/api/policy/search")
def policy_search(q: str, k: int = 5):
    return services.search_policy(q, max(1, min(k, 10)))


@app.post("/api/chat")
def chat(body: ChatIn):
    try:
        return agent.chat(body.sessionId, body.message, body.channel)
    except AgentNotConfigured as e:
        raise HTTPException(status_code=503, detail=str(e))
    except Exception as e:
        audit.log("chat_error", error=type(e).__name__, detail=str(e)[:300])
        raise HTTPException(status_code=502, detail=f"Agent call failed: {type(e).__name__}: {str(e)[:300]}")


@app.post("/api/chat/{session_id}/reset")
def chat_reset(session_id: str):
    agent.reset(session_id)
    return {"ok": True}


@app.get("/api/realtime/status")
def realtime_status():
    return realtime.status()


@app.post("/api/realtime/prepare")
def realtime_prepare():
    if config.AZURE_REALTIME_ENDPOINT:
        realtime.prepare_in_background()
    return {"ok": True}


@app.post("/api/realtime/session")
def realtime_session(body: RealtimeSessionIn):
    try:
        return realtime.create_call(body.sdp)
    except realtime.RealtimeNotConfigured as e:
        raise HTTPException(status_code=503, detail=str(e))
    except Exception as e:
        audit.log("voice_error", error=type(e).__name__, detail=str(e)[:300])
        raise HTTPException(status_code=502, detail=f"Realtime session failed: {str(e)[:300]}")


@app.post("/api/realtime/tool")
def realtime_tool(body: RealtimeToolIn):
    return realtime.run_tool(body.sessionId, body.name, body.arguments)


@app.post("/api/confirmations")
def create_confirmation(body: ConfirmationIn, _: identity.User = Depends(require_approver)):
    try:
        return services.request_confirmation([i.model_dump() for i in body.items], body.sessionId, "user (manual)")
    except (ValueError, confirm.ConfirmationError) as e:
        raise _bad_request(e)


@app.post("/api/confirmations/{confirmation_id}/confirm")
def execute_confirmation(confirmation_id: str, body: ExecuteIn, _: identity.User = Depends(require_approver)):
    try:
        out = services.execute_confirmation(confirmation_id, body.comments)
    except confirm.ConfirmationError as e:
        raise _bad_request(e)
    summary = "; ".join(f"{r['itemId']} {r['action']}: {r['status']} -> "
                        f"{r['result'].get('newStage') or r['result'].get('newWorkflowState') or r['result'].get('error')}"
                        for r in out["results"])
    agent.note(out.get("sessionId"), f"System note: the user confirmed {confirmation_id}. Results: {summary}")
    return out


@app.post("/api/confirmations/{confirmation_id}/cancel")
def cancel_confirmation(confirmation_id: str):
    try:
        out = services.cancel_confirmation(confirmation_id)
    except confirm.ConfirmationError as e:
        raise _bad_request(e)
    agent.note(out.get("sessionId"), f"System note: the user cancelled {confirmation_id}; nothing was executed.")
    return out


@app.get("/api/audit")
def audit_log(limit: int = 200):
    user = identity.current()
    if not (user.is_approver or user.is_admin):
        raise HTTPException(status_code=403, detail="The audit trail is available to approvers and administrators.")
    return {"events": audit.recent(max(1, min(limit, 1000)))}


@app.post("/api/reset")
def reset():
    if services.store.live or auth.enabled():
        raise HTTPException(status_code=403, detail="Demo reset is only available in the demo configuration.")
    return services.reset_demo()


# ---------------------------------------------------------------- rule administration

Severity = Literal["blocking", "review", "advisory"]
Operator = Literal[">", ">=", "<", "<=", "=", "!=", "contains", "not contains", "is empty", "is not empty"]
ADMIN_ACTOR = "Rules admin"


class AdminLoginIn(BaseModel):
    key: str = Field(min_length=1, max_length=200)


class BuiltinRulePatch(BaseModel):
    enabled: bool | None = None
    removed: bool | None = None
    severity: Severity | None = None
    title: str | None = Field(default=None, min_length=3, max_length=160)
    short: str | None = Field(default=None, max_length=80)
    citation: str | None = Field(default=None, max_length=120)


class ConditionIn(BaseModel):
    field: str = Field(min_length=1, max_length=40)
    op: Operator
    value: bool | float | Annotated[str, Field(max_length=120)] | None = None


class CustomRuleIn(BaseModel):
    system: Literal["invoice", "memo"]
    title: str = Field(min_length=3, max_length=160)
    short: str = Field(default="", max_length=80)
    message: str = Field(default="", max_length=400)
    citation: str = Field(default="", max_length=120)
    severity: Severity = "review"
    enabled: bool = True
    match: Literal["all", "any"] = "all"
    conditions: list[ConditionIn] = Field(min_length=1, max_length=5)


class RequirementIn(BaseModel):
    id: str = Field(pattern=r"^[A-Z][A-Z0-9]{0,5}$")
    title: str = Field(min_length=2, max_length=80)
    requirement: str = Field(min_length=2, max_length=300)
    checks: list[Annotated[str, Field(pattern=r"^(I\d{2}|C\d{3})$")]] = Field(min_length=1, max_length=10)


class RequirementsIn(BaseModel):
    requirements: list[RequirementIn] = Field(min_length=1, max_length=15)


class ParamsIn(BaseModel):
    invoiceCtsoMinAed: int = Field(gt=0, le=1_000_000_000)
    cfoAboveAed: int = Field(gt=0, le=1_000_000_000)
    ceoAboveAed: int = Field(gt=0, le=1_000_000_000)
    slaWorkingDays: int = Field(ge=1, le=10)
    noPoApprovers: list[Annotated[str, Field(min_length=2, max_length=60)]] = Field(min_length=1, max_length=6)


def _can_edit_rules(request: Request) -> bool:
    if auth.enabled():
        return identity.current().is_admin
    return access.is_admin(request.cookies.get(access.ADMIN_COOKIE))


def require_admin(request: Request) -> str:
    if not _can_edit_rules(request):
        detail = ("Rule administration needs the Approvals.Admin role (rules administrators security group)." if auth.enabled()
                  else "Unlock editing with the admin key first.")
        raise HTTPException(status_code=403, detail=detail)
    return identity.upn() if auth.enabled() else ADMIN_ACTOR


def _rules_view(request: Request) -> dict:
    return {**rules.catalogue(), "canEdit": _can_edit_rules(request),
            "adminConfigured": access.admin_configured() and not auth.enabled(), "adminByRole": auth.enabled()}


def _rules_call(fn, *args) -> None:
    try:
        fn(*args)
    except rules.RuleError as e:
        raise _bad_request(e) from e


@app.get("/api/admin/rules")
def admin_rules(request: Request):
    return _rules_view(request)


@app.post("/api/admin/login")
def admin_login(body: AdminLoginIn, request: Request):
    client = request.client.host if request.client else "unknown"
    if access.rate_limited(client):
        audit.log("admin_denied", ip=client, reason="rate limited")
        raise HTTPException(status_code=429, detail="Too many attempts. Try again in a few minutes.")
    if not access.check_admin_key(body.key):
        access.record_failure(client)
        audit.log("admin_denied", ip=client, reason="invalid key")
        raise HTTPException(status_code=401, detail="That admin key is not valid.")
    audit.log("admin_granted", ip=client)
    secure = request.headers.get("x-forwarded-proto", request.url.scheme) == "https"
    response = JSONResponse({"ok": True})
    response.set_cookie(access.ADMIN_COOKIE, access.issue_admin(), max_age=access.ADMIN_TTL_SECONDS, httponly=True,
                        secure=secure, samesite="strict", path="/api/admin")
    return response


@app.post("/api/admin/logout")
def admin_logout():
    response = JSONResponse({"ok": True})
    response.delete_cookie(access.ADMIN_COOKIE, path="/api/admin")
    return response


@app.put("/api/admin/rules/{rule_id}")
def admin_update_rule(rule_id: str, body: BuiltinRulePatch, request: Request, actor: str = Depends(require_admin)):
    patch = body.model_dump(exclude_none=True)
    if not patch:
        raise HTTPException(status_code=400, detail="Nothing to change.")
    _rules_call(rules.update_builtin, rule_id, patch, actor)
    return _rules_view(request)


@app.post("/api/admin/custom-rules")
def admin_create_custom(body: CustomRuleIn, request: Request, actor: str = Depends(require_admin)):
    _rules_call(rules.create_custom, body.model_dump(), actor)
    return _rules_view(request)


@app.put("/api/admin/custom-rules/{rule_id}")
def admin_update_custom(rule_id: str, body: CustomRuleIn, request: Request, actor: str = Depends(require_admin)):
    _rules_call(rules.update_custom, rule_id, body.model_dump(), actor)
    return _rules_view(request)


@app.delete("/api/admin/custom-rules/{rule_id}")
def admin_delete_custom(rule_id: str, request: Request, actor: str = Depends(require_admin)):
    _rules_call(rules.delete_custom, rule_id, actor)
    return _rules_view(request)


@app.put("/api/admin/requirements")
def admin_requirements(body: RequirementsIn, request: Request, actor: str = Depends(require_admin)):
    _rules_call(rules.set_requirements, [r.model_dump() for r in body.requirements], actor)
    return _rules_view(request)


@app.put("/api/admin/params")
def admin_params(body: ParamsIn, request: Request, actor: str = Depends(require_admin)):
    _rules_call(rules.set_params, body.model_dump(), actor)
    return _rules_view(request)


@app.post("/api/admin/restore-defaults")
def admin_restore(request: Request, actor: str = Depends(require_admin)):
    rules.restore_defaults(actor)
    return _rules_view(request)


def main() -> None:
    import uvicorn

    uvicorn.run("app.main:app", host=config.APP_HOST, port=config.APP_PORT, reload=False)


if __name__ == "__main__":
    main()
