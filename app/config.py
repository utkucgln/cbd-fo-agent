from __future__ import annotations

import os
import secrets
from pathlib import Path

from dotenv import load_dotenv

ROOT = Path(__file__).resolve().parent.parent
load_dotenv(ROOT / ".env")

GUIDES_DIR = ROOT / "docs"
DATA_DIR = ROOT / "data"
SEED_DOCS_DIR = DATA_DIR / "seed" / "docs"
RUNTIME_DIR = DATA_DIR / "runtime"
STATE_FILE = RUNTIME_DIR / "state.json"
AUDIT_FILE = RUNTIME_DIR / "audit.jsonl"
WEB_DIR = ROOT / "web"


def _env(name: str, default: str = "") -> str:
    return os.getenv(name, default).strip()


def _flag(name: str, default: bool = False) -> bool:
    return _env(name, "true" if default else "false").lower() in ("1", "true", "yes", "on")


# ---------------------------------------------------------------- Azure OpenAI (customer-provided endpoint)
# The endpoint can be the Azure OpenAI account itself or the Citadel AI gateway (APIM). With AZURE_OPENAI_AUTH=api-key
# the key is sent in the `api-key` header, which is what a Citadel access contract issues.
AZURE_OPENAI_ENDPOINT = _env("AZURE_OPENAI_ENDPOINT")
AZURE_OPENAI_DEPLOYMENT = _env("AZURE_OPENAI_DEPLOYMENT", "gpt-5-mini")
AZURE_OPENAI_API_VERSION = _env("AZURE_OPENAI_API_VERSION", "2025-04-01-preview")
AZURE_OPENAI_API_KEY = _env("AZURE_OPENAI_API_KEY")
AZURE_OPENAI_AUTH = _env("AZURE_OPENAI_AUTH", "api-key" if AZURE_OPENAI_API_KEY else "entra").lower()
AZURE_OPENAI_TOKEN_SCOPE = _env("AZURE_OPENAI_TOKEN_SCOPE", "https://cognitiveservices.azure.com/.default")
AZURE_TENANT_ID = _env("AZURE_TENANT_ID") or None
AGENT_REASONING_EFFORT = _env("AGENT_REASONING_EFFORT", "low")

# Speech-to-speech model for the Teams voice experience (WebRTC, GA /openai/v1 endpoints).
AZURE_REALTIME_ENDPOINT = _env("AZURE_REALTIME_ENDPOINT").rstrip("/")
AZURE_REALTIME_DEPLOYMENT = _env("AZURE_REALTIME_DEPLOYMENT", "gpt-realtime-1.5")
AZURE_REALTIME_VOICE = _env("AZURE_REALTIME_VOICE", "marin")
AZURE_REALTIME_TRANSCRIBE_MODEL = _env("AZURE_REALTIME_TRANSCRIBE_MODEL", "whisper-1")
AZURE_REALTIME_API_KEY = _env("AZURE_REALTIME_API_KEY")
AZURE_REALTIME_AUTH = _env("AZURE_REALTIME_AUTH", "api-key" if AZURE_REALTIME_API_KEY else "entra").lower()

# Nightly review job: optional executive summary worded by the same Azure OpenAI endpoint (standard chat completions).
NIGHTLY_LLM_SUMMARY = _flag("NIGHTLY_LLM_SUMMARY", True)
NIGHTLY_DEPLOYMENT = _env("NIGHTLY_DEPLOYMENT") or AZURE_OPENAI_DEPLOYMENT
NIGHTLY_FILE = RUNTIME_DIR / "nightly.json"

# ---------------------------------------------------------------- identity and access
# accesskey: shared access key for demos. entra: Microsoft Entra ID sign-in (Teams SSO or browser), app roles / groups.
AUTH_MODE = _env("AUTH_MODE", "accesskey").lower()
ENTRA_TENANT_ID = _env("ENTRA_TENANT_ID") or (AZURE_TENANT_ID or "")
ENTRA_CLIENT_ID = _env("ENTRA_CLIENT_ID")
ENTRA_APP_ID_URI = _env("ENTRA_APP_ID_URI") or (f"api://{ENTRA_CLIENT_ID}" if ENTRA_CLIENT_ID else "")
ENTRA_CLIENT_SECRET = _env("ENTRA_CLIENT_SECRET")
# Security groups (object IDs, comma separated) as an alternative to app-role assignment.
ENTRA_GROUP_USERS = [g.strip() for g in _env("ENTRA_GROUP_USERS").split(",") if g.strip()]
ENTRA_GROUP_APPROVERS = [g.strip() for g in _env("ENTRA_GROUP_APPROVERS").split(",") if g.strip()]
ENTRA_GROUP_ADMINS = [g.strip() for g in _env("ENTRA_GROUP_ADMINS").split(",") if g.strip()]
PUBLIC_BASE_URL = _env("PUBLIC_BASE_URL").rstrip("/")
# Hosts allowed to frame the UI. Teams, Microsoft 365 and Outlook hosts per the Teams tab requirements.
TEAMS_FRAME_ANCESTORS = ("teams.microsoft.com *.teams.microsoft.com *.cloud.microsoft *.office.com *.microsoft365.com "
                         "outlook.office.com outlook.office365.com")
FRAME_ANCESTORS = _env("FRAME_ANCESTORS") or ("'self' " + TEAMS_FRAME_ANCESTORS if AUTH_MODE == "entra" else "'self'")

# ---------------------------------------------------------------- connectors (mock for demos, live in production)
# Subscription key of the Citadel access contract that grants the MCP tools (sent with every MCP call when set).
CITADEL_API_KEY = _env("CITADEL_API_KEY")
CITADEL_API_KEY_HEADER = _env("CITADEL_API_KEY_HEADER", "api-key")

ERP_MODE = _env("ERP_MODE", "mock").lower()
ERP_MCP_URL = _env("ERP_MCP_URL")
ERP_RESOURCE = _env("ERP_RESOURCE").rstrip("/")  # https://<env>.operations.dynamics.com
ERP_MAPPING_FILE = Path(_env("ERP_MAPPING_FILE") or str(ROOT / "config" / "erp-mapping.json"))

MEMO_MODE = _env("MEMO_MODE", "mock").lower()
MEMO_MCP_URL = _env("MEMO_MCP_URL")
MEMO_MCP_SCOPE = _env("MEMO_MCP_SCOPE")  # api://<memo-mcp-app-id>/Memos.ReadWrite

WORKIQ_MODE = _env("WORKIQ_MODE", "simulated").lower()
WORKIQ_MCP_URL = _env("WORKIQ_MCP_URL", "https://workiq.svc.cloud.microsoft/mcp")
WORKIQ_SCOPE = _env("WORKIQ_SCOPE", "api://workiq.svc.cloud.microsoft/WorkIQAgent.Ask")

KNOWLEDGE_MODE = _env("KNOWLEDGE_MODE", "local").lower()
FOUNDRY_IQ_ENDPOINT = _env("FOUNDRY_IQ_ENDPOINT").rstrip("/")  # https://<search>.search.windows.net
FOUNDRY_IQ_KNOWLEDGE_BASE = _env("FOUNDRY_IQ_KNOWLEDGE_BASE", "cbd-approvals-kb")
FOUNDRY_IQ_KNOWLEDGE_SOURCE = _env("FOUNDRY_IQ_KNOWLEDGE_SOURCE", "cbd-approvals-guides")
FOUNDRY_IQ_INDEX = _env("FOUNDRY_IQ_INDEX", "cbd-approvals-guides")
FOUNDRY_IQ_API_VERSION = _env("FOUNDRY_IQ_API_VERSION", "2026-04-01")
FOUNDRY_IQ_API_KEY = _env("FOUNDRY_IQ_API_KEY")

# Memo portal MCP server (app.memo_mcp_server): mock state or the SharePoint memo list through Microsoft Graph.
MEMO_BACKEND = _env("MEMO_BACKEND", "mock").lower()
MEMO_MCP_PORT = int(_env("MEMO_MCP_PORT", "8766"))
MEMO_MCP_PUBLIC_URL = _env("MEMO_MCP_PUBLIC_URL").rstrip("/")
MEMO_MCP_CLIENT_ID = _env("MEMO_MCP_CLIENT_ID")  # app registration of the memo MCP server (token audience)
MEMO_MCP_CLIENT_SECRET = _env("MEMO_MCP_CLIENT_SECRET")
MEMO_MCP_ALLOWED_HOSTS = [h.strip() for h in _env("MEMO_MCP_ALLOWED_HOSTS").split(",") if h.strip()]
SHAREPOINT_SITE_ID = _env("SHAREPOINT_SITE_ID")
SHAREPOINT_MEMO_LIST = _env("SHAREPOINT_MEMO_LIST", "Memos")
SHAREPOINT_ATTACHMENTS_DRIVE = _env("SHAREPOINT_ATTACHMENTS_DRIVE", "Memo Attachments")
SHAREPOINT_MAPPING_FILE = Path(_env("SHAREPOINT_MAPPING_FILE") or str(ROOT / "config" / "sharepoint-memo-mapping.json"))

APPROVER_NAME = os.getenv("DEMO_APPROVER_NAME", "Demo CTSO").strip()
APPROVER_UPN = os.getenv("DEMO_APPROVER_UPN", "ctso@demo.local").strip()

# Shared by the web app and the F&O mock MCP server so tokens minted by one verify in the other.
CONFIRMATION_SECRET = os.getenv("CONFIRMATION_SECRET", "").strip() or secrets.token_hex(32)
CONFIRMATION_TTL_SECONDS = int(os.getenv("CONFIRMATION_TTL_SECONDS", "600"))

APP_HOST = os.getenv("APP_HOST", "127.0.0.1")
APP_PORT = int(os.getenv("APP_PORT", "8070"))
MCP_PORT = int(os.getenv("FO_MCP_PORT", "8765"))

# Access key for the public demo; empty disables the gate (local development only).
DEMO_ACCESS_KEY = os.getenv("DEMO_ACCESS_KEY", "").strip()
# Admin key for editing the rule set; empty allows edits only when the access gate is also off (local development).
DEMO_ADMIN_KEY = os.getenv("DEMO_ADMIN_KEY", "").strip()
