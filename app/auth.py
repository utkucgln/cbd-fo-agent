"""Microsoft Entra ID sign-in for AUTH_MODE=entra.

- Teams tab: TeamsJS getAuthToken() returns an access token for this app (scope access_as_user); the page posts it to
  /api/auth/teams, and every API call may also carry it as a Bearer token.
- Browser: authorization code flow with PKCE (/auth/login -> /auth/callback) for the same scope.
- Authorization: app roles (Approvals.User / Approvals.Approver / Approvals.Admin) assigned to security groups on the
  enterprise application, or security group object IDs configured in ENTRA_GROUP_*.
- Downstream calls (Work IQ, Dynamics 365 ERP MCP, memo portal MCP) use on-behalf-of tokens for the signed-in user.
  Background jobs without a user use the app's client credentials.
"""
from __future__ import annotations

import os
import secrets
import threading
import time
from functools import lru_cache
from pathlib import Path

import jwt
import msal

from . import config, identity

SESSION_COOKIE = "approvals_session"
SCOPE_NAME = "access_as_user"
_FLOW_TTL = 600


class AuthError(Exception):
    pass


def enabled() -> bool:
    return config.AUTH_MODE == "entra"


def _authority() -> str:
    return f"https://login.microsoftonline.com/{config.ENTRA_TENANT_ID}"


@lru_cache(maxsize=1)
def _jwks() -> jwt.PyJWKClient:
    return jwt.PyJWKClient(f"{_authority()}/discovery/v2.0/keys", cache_keys=True, lifespan=3600, timeout=10)


def _issuers() -> set[str]:
    tid = config.ENTRA_TENANT_ID
    # Teams SSO tokens are v1 unless the app registration sets accessTokenAcceptedVersion=2.
    return {f"https://login.microsoftonline.com/{tid}/v2.0", f"https://sts.windows.net/{tid}/"}


def validate(token: str, audiences: list[str] | None = None, required_scope: str | None = SCOPE_NAME) -> dict:
    """Validate signature, issuer, audience, expiry and tenant of an Entra access token; return its claims."""
    try:
        key = _jwks().get_signing_key_from_jwt(token).key
        claims = jwt.decode(token, key, algorithms=["RS256"],
                            audience=audiences or [a for a in (config.ENTRA_CLIENT_ID, config.ENTRA_APP_ID_URI) if a],
                            options={"require": ["exp", "iat", "aud", "iss"]}, leeway=60)
    except jwt.PyJWTError as e:
        raise AuthError(f"Invalid token: {e}") from e
    if claims.get("iss") not in _issuers() or claims.get("tid") != config.ENTRA_TENANT_ID:
        raise AuthError("Token was issued by another tenant.")
    if required_scope and required_scope not in str(claims.get("scp", "")).split():
        raise AuthError(f"Token does not carry the delegated scope '{required_scope}'.")
    return claims


def roles_from_claims(claims: dict) -> frozenset[str]:
    roles = set(claims.get("roles") or [])
    groups = set(claims.get("groups") or [])
    if groups & set(config.ENTRA_GROUP_USERS):
        roles.add(identity.ROLE_USER)
    if groups & set(config.ENTRA_GROUP_APPROVERS):
        roles.add(identity.ROLE_APPROVER)
    if groups & set(config.ENTRA_GROUP_ADMINS):
        roles.add(identity.ROLE_ADMIN)
    if roles & {identity.ROLE_APPROVER, identity.ROLE_ADMIN}:
        roles.add(identity.ROLE_USER)
    return frozenset(r for r in roles if r in (identity.ROLE_USER, identity.ROLE_APPROVER, identity.ROLE_ADMIN))


def user_from_token(token: str) -> identity.User:
    claims = validate(token)
    roles = roles_from_claims(claims)
    if identity.ROLE_USER not in roles:
        raise AuthError("You are not assigned to the CTSO Approvals app. Ask your administrator to add you to an approvals security group.")
    upn = claims.get("preferred_username") or claims.get("upn") or claims.get("unique_name") or claims["oid"]
    return identity.User(oid=claims["oid"], upn=upn, name=claims.get("name") or upn, roles=roles, assertion=token)


# ---------------------------------------------------------------- server-side sessions
# Sessions hold the validated user (with the OBO assertion) in memory and expire with the access token.
# The deployment runs one replica; move this to Redis before scaling out.
_sessions: dict[str, tuple[identity.User, float]] = {}
_lock = threading.Lock()


def _expiry(token: str) -> float:
    return float(jwt.decode(token, options={"verify_signature": False}).get("exp", time.time() + 3600))


def create_session(user: identity.User) -> tuple[str, int]:
    sid = secrets.token_urlsafe(32)
    exp = _expiry(user.assertion) if user.assertion else time.time() + 3600
    now = time.time()
    with _lock:
        for k in [k for k, (_, e) in _sessions.items() if e < now]:
            del _sessions[k]
        _sessions[sid] = (user, exp)
    return sid, max(60, int(exp - now))


def session_user(sid: str | None) -> identity.User | None:
    if not sid:
        return None
    with _lock:
        entry = _sessions.get(sid)
    if not entry or entry[1] < time.time():
        return None
    return entry[0]


def end_session(sid: str | None) -> None:
    with _lock:
        _sessions.pop(sid or "", None)


def bearer_user(header: str | None) -> identity.User | None:
    if not header or not header.lower().startswith("bearer "):
        return None
    try:
        return user_from_token(header[7:].strip())
    except AuthError:
        return None


# ---------------------------------------------------------------- confidential client (browser sign-in and OBO)

def _federated_assertion() -> str:
    return Path(os.environ["AZURE_FEDERATED_TOKEN_FILE"]).read_text(encoding="utf-8").strip()


def _client_credential(secret: str):
    if secret:
        return secret
    if os.getenv("AZURE_FEDERATED_TOKEN_FILE"):
        # AKS workload identity: the service-account token is trusted by a federated credential on the app registration.
        return {"client_assertion": _federated_assertion}
    raise AuthError("No client credential: set ENTRA_CLIENT_SECRET or run with AKS workload identity.")


@lru_cache(maxsize=4)
def confidential_app(client_id: str = "", secret: str = "") -> msal.ConfidentialClientApplication:
    return msal.ConfidentialClientApplication(client_id or config.ENTRA_CLIENT_ID, authority=_authority(),
                                              client_credential=_client_credential(secret or config.ENTRA_CLIENT_SECRET),
                                              token_cache=msal.TokenCache())


def downstream_token(scope: str, app: msal.ConfidentialClientApplication | None = None) -> str:
    """On-behalf-of token for the signed-in user; client-credentials token for background jobs."""
    app = app or confidential_app()
    user = identity.current()
    if user.assertion:
        result = app.acquire_token_on_behalf_of(user.assertion, scopes=[scope])
    else:
        resource = scope.rsplit("/", 1)[0] if not scope.endswith("/.default") else scope[: -len("/.default")]
        result = app.acquire_token_for_client(scopes=[f"{resource}/.default"])
    if "access_token" not in result:
        raise AuthError(f"Token for {scope} failed: {result.get('error')}: {str(result.get('error_description', ''))[:240]}")
    return result["access_token"]


# Browser sign-in: pending authorization code flows keyed by their state value.
_flows: dict[str, tuple[dict, float, str]] = {}


def redirect_uri() -> str:
    return f"{config.PUBLIC_BASE_URL}/auth/callback"


def start_login(next_path: str) -> tuple[str, str]:
    flow = confidential_app().initiate_auth_code_flow([f"{config.ENTRA_APP_ID_URI}/{SCOPE_NAME}"], redirect_uri=redirect_uri())
    now = time.time()
    with _lock:
        for k in [k for k, (_, e, _n) in _flows.items() if e < now]:
            del _flows[k]
        _flows[flow["state"]] = (flow, now + _FLOW_TTL, next_path)
    return flow["auth_uri"], flow["state"]


def finish_login(params: dict, state_cookie: str | None) -> tuple[identity.User, str]:
    state = params.get("state", "")
    if not state or state != state_cookie:
        raise AuthError("Sign-in state mismatch. Start again.")
    with _lock:
        entry = _flows.pop(state, None)
    if not entry or entry[1] < time.time():
        raise AuthError("Sign-in expired. Start again.")
    flow, _, next_path = entry
    result = confidential_app().acquire_token_by_auth_code_flow(flow, params)
    if "access_token" not in result:
        raise AuthError(f"Sign-in failed: {result.get('error')}: {str(result.get('error_description', ''))[:240]}")
    return user_from_token(result["access_token"]), next_path or "/"
