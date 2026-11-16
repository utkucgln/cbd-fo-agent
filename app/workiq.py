"""Work IQ: work context from the approver's Microsoft 365 (mail, meetings, Teams chats, files).

WORKIQ_MODE=simulated (default) returns synthetic signals for the demo items. WORKIQ_MODE=mcp calls the Work IQ MCP
server's `retrieve` tool on behalf of the signed-in approver (directly or through the Citadel gateway), so results are
limited to what that user can already see in Microsoft 365.
"""
from __future__ import annotations

import re
import time as _time
from datetime import date, datetime, time, timedelta

from . import auth, config, identity, mcp_client
from .workdays import add_workdays

SOURCE = "Work IQ (simulated)"

# (kind, days ago, hh:mm, title, from/organizer, snippet, relevance)
_SIGNALS: dict[str, dict] = {
    "MEMO-1042": {
        "insight": "Negotiation notes confirm the 3% uplift and the unchanged 2,000-seat count quoted by Northwind.",
        "signals": [
            ("meeting", 6, "10:00", "Northwind renewal negotiation", "IT Vendor Management (demo)",
             "Agreed 3% uplift, seat count unchanged at 2,000. Vendor to issue final quote NW-Q-2611.", "supports"),
            ("email", 12, "09:12", "Final renewal quote NW-Q-2611", "Account Manager, Northwind Secure Systems",
             "Please find attached our final renewal quotation for 2,000 endpoint protection seats.", "context"),
        ],
    },
    "MEMO-1057": {
        "insight": "Litware already emailed a corrected SOW (indemnity removed, pages numbered), and the PIC minutes exist on SharePoint. Two of the three issues can be fixed quickly.",
        "signals": [
            ("email", 1, "16:40", "Revised SOW LIT-SOW-0420 v2", "Delivery Lead, Litware Integration Partners",
             "Attached v2: indemnity clause removed and sequential page numbering added, as requested by Procurement.", "supports"),
            ("file", 41, "11:05", "PIC minutes - Aug 2026 - Digital Onboarding 2.0.docx", "PIC Secretariat (demo)",
             "Business case Digital Onboarding 2.0 approved by PIC. Not attached to the memo.", "supports"),
            ("chat", 2, "13:22", "Head of IT (demo)", "Head of IT (demo)",
             "The CFO is aware of the onboarding spend. Please make sure it is routed via CFO before LPO.", "supports"),
        ],
    },
    "MEMO-1063": {
        "insight": "The VCR for this enhancement was submitted three days ago and is expected to complete on Thursday.",
        "signals": [
            ("email", 3, "08:50", "VCR-2026-0418 submitted - credit decision enhancement", "IT Vendor Management (demo)",
             "VCR raised in the vendor portal; expected status Completed by Thursday.", "supports"),
        ],
    },
    "MEMO-1068": {
        "insight": "Northwind offered to merge these 500 seats into the renewal quote. One consolidated memo is possible.",
        "signals": [
            ("email", 8, "15:30", "Additional 500 seats - can co-term with renewal", "Account Manager, Northwind Secure Systems",
             "Happy to merge the additional seats into renewal quote NW-Q-2611 so both share one term.", "supports"),
        ],
    },
    "MEMO-1071": {
        "insight": "The steering committee endorsed the single-source justification and the CEO was briefed.",
        "signals": [
            ("meeting", 9, "14:00", "Core Platform Resilience steering committee", "Head of Infrastructure (demo)",
             "SSJ for Tailspin endorsed. CEO briefed on the AED 520K managed service.", "supports"),
            ("file", 10, "17:45", "SSJ - Tailspin 24x7 monitoring - signed.pdf", "Procurement (demo)",
             "Signed single-source justification.", "context"),
        ],
    },
    "INV-DEMO-0001": {
        "insight": "The project manager confirmed milestone 2 acceptance in Teams.",
        "signals": [
            ("chat", 4, "11:18", "Data platform migration PM (demo)", "Data platform migration PM (demo)",
             "Milestone 2 (landing zone build) accepted. Acceptance certificate signed and filed.", "supports"),
        ],
    },
    "INV-DEMO-0002": {
        "insight": "Technology Finance chased this invoice yesterday. It is overdue at your gate.",
        "signals": [
            ("email", 1, "09:05", "Reminder: Proseware September invoice pending at CTSO", "Technology Finance (demo)",
             "This invoice has been at the CTSO step for four working days.", "context"),
        ],
    },
    "INV-DEMO-0003": {
        "insight": "Technology Finance already acknowledged the routing error for invoices under AED 10K and raised a fix.",
        "signals": [
            ("chat", 1, "15:02", "Technology Finance (demo)", "Technology Finance (demo)",
             "Print invoices under 10K are reaching CTSO by mistake. Workflow fix ticket raised.", "supports"),
        ],
    },
    "INV-DEMO-0004": {
        "insight": "The network PM emailed wave 1 acceptance.",
        "signals": [
            ("email", 5, "18:10", "Wave 1 branches cut over successfully", "Network Programme PM (demo)",
             "All wave 1 branches are live on the new network. Acceptance note attached.", "supports"),
        ],
    },
    "INV-DEMO-0005": {
        "insight": "The wave 3 sign-off meeting took place last week.",
        "signals": [
            ("meeting", 6, "12:00", "SIEM onboarding wave 3 sign-off", "Cyber Security Operations (demo)",
             "Wave 3 sources onboarded and validated. Signed off by the SOC lead.", "supports"),
        ],
    },
    "INV-DEMO-0006": {
        "insight": "Wide World Telecom's billing team already admitted quoting the wrong PO and offered a corrected invoice. The service itself met its SLA.",
        "signals": [
            ("email", 1, "14:26", "RE: WWT-SDW-2609 - PO reference", "Billing, Wide World Telecom",
             "Apologies, our template picked up the branch refresh PO. We will reissue WWT-SDW-2609 against the SD-WAN PO.", "supports"),
            ("file", 7, "10:30", "SD-WAN service report - September 2026.pdf", "Wide World Telecom",
             "Availability 99.97% against a 99.9% SLA.", "context"),
        ],
    },
    "INV-DEMO-0007": {
        "insight": "Adatum itself says this invoice was sent in error. It duplicates the paid September invoice.",
        "signals": [
            ("email", 1, "11:47", "Please disregard ADT-INV-2609-R1", "Accounts Receivable, Adatum Managed Services",
             "ADT-INV-2609-R1 was submitted in error and duplicates ADT-INV-2609, which is already paid. Please withdraw it.", "supports"),
            ("chat", 1, "12:15", "Technology Finance (demo)", "Technology Finance (demo)",
             "Adatum asked us to withdraw R1. It needs a Request Change at your step.", "supports"),
        ],
    },
    "INV-DEMO-0008": {
        "insight": "You joined the 1 October incident bridge where Tailspin was engaged; Procurement approved the no-PO exception the next day.",
        "signals": [
            ("meeting", 18, "07:30", "P1 incident bridge - SOC alert storm", "Cyber Security Operations (demo)",
             "Tailspin incident responders engaged under the MSA for up to 5 days. Procurement to authorise without PO.", "supports"),
            ("email", 17, "10:42", "Tailspin - emergency incident response without a PO", "Head of Procurement (demo)",
             "Approved to process invoice TMS-IR-2610 without a PO, up to AED 38,500 excluding VAT. Ref NOPO-2026-014.", "supports"),
        ],
    },
}

_APP = {"email": "Outlook", "meeting": "Teams meeting", "chat": "Teams chat", "file": "SharePoint"}


def live() -> bool:
    return config.WORKIQ_MODE == "mcp"


def work_context(item_id: str, as_of: date, query: str | None = None) -> dict:
    if live():
        # Queue rows pass no query: one Work IQ call per row would make the inbox slow and costly.
        return live_context(item_id, query) if query else {"source": LIVE_SOURCE, "insight": None, "signals": []}
    entry = _SIGNALS.get(item_id)
    if not entry:
        return {"source": SOURCE, "insight": None, "signals": []}
    signals = []
    for kind, days, hhmm, title, who, snippet, relevance in entry["signals"]:
        d = add_workdays(as_of, -days) if days < 15 else as_of - timedelta(days=days)
        h, m = map(int, hhmm.split(":"))
        signals.append({"kind": kind, "app": _APP[kind], "title": title, "from": who, "snippet": snippet,
                        "relevance": relevance, "when": datetime.combine(d, time(h, m)).isoformat(timespec="minutes")})
    signals.sort(key=lambda s: s["when"], reverse=True)
    return {"source": SOURCE, "insight": entry["insight"], "signals": signals}


# ---------------------------------------------------------------- live: Work IQ MCP `retrieve` (delegated, as the user)

LIVE_SOURCE = "Work IQ"
CAPABILITIES = [{"name": "Email"}, {"name": "Meetings"}, {"name": "TeamsMessages"}, {"name": "OneDriveAndSharePoint"}]
_KINDS = {"message": "email", "email": "email", "event": "meeting", "meeting": "meeting", "chatmessage": "chat",
          "teamsmessage": "chat", "document": "file", "driveitem": "file", "listitem": "file"}
_CACHE_SECONDS = 600
_cache: dict[tuple[str, str], tuple[float, dict]] = {}


def _first_meta(hit: dict) -> dict:
    meta = hit.get("resourceMetadata") or {}
    return next((v for v in meta.values() if isinstance(v, dict)), meta)


def to_context(payload: dict) -> dict:
    """Map a retrieve payload (application/vnd.ms-workiq.retrieval) to the context shape the UI and agent use."""
    signals = []
    for hit in (payload.get("retrievalHits") or [])[:6]:
        meta = _first_meta(hit)
        kind = _KINDS.get(str(hit.get("entityType", "")).replace("#microsoft.graph.", "").lower(), "file")
        signals.append({"kind": kind, "app": _APP[kind], "title": meta.get("title") or meta.get("subject") or hit.get("webUrl", ""),
                        "from": meta.get("authorName") or meta.get("from") or meta.get("organizerName") or "",
                        "snippet": meta.get("summary") or meta.get("preview") or "", "relevance": "context",
                        "when": meta.get("occurrenceTime") or meta.get("lastModifiedDateTime") or "", "url": hit.get("webUrl")})
    text = re.sub(r"\[\^[^\]]+\]", "", payload.get("markdown") or "").strip()
    insight = text.split("\n", 1)[0][:240] if text else None
    return {"source": LIVE_SOURCE, "insight": insight, "signals": signals, "grounding": text[:4000],
            "status": payload.get("stoppedReason")}


def live_context(item_id: str, query: str) -> dict:
    key = (identity.current().oid, item_id)
    hit = _cache.get(key)
    if hit and hit[0] > _time.time():
        return hit[1]
    try:
        token = auth.downstream_token(config.WORKIQ_SCOPE)
        raw = mcp_client.call(config.WORKIQ_MCP_URL, "retrieve", {"query": query, "strategy": "grounding", "capabilities": CAPABILITIES},
                              token=token, timeout=45)
        payload = raw.get("application/vnd.ms-workiq.retrieval", raw) if isinstance(raw, dict) else {"markdown": str(raw)}
        ctx = to_context(payload)
    except (auth.AuthError, mcp_client.McpError) as e:
        return {"source": LIVE_SOURCE, "insight": None, "signals": [], "error": str(e)[:300]}
    _cache[key] = (_time.time() + _CACHE_SECONDS, ctx)
    return ctx
