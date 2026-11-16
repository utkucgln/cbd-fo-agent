"""Builds the production Bill of Quantities (BOQ) with Azure list prices for the CTSO Approvals Agent.

Unit prices come live from the public Azure Retail Prices API (USD retail list, UAE North). Quantities are Excel
formulas over the Sizing sheet, so volumes and usage assumptions can be changed in the workbook.

Run:  .venv\\Scripts\\python.exe scripts/build_boq.py   ->  boq/CBD-CTSO-Approvals-Agent-BOQ.xlsx
"""
from __future__ import annotations

import datetime as dt
from pathlib import Path

import httpx
from openpyxl import Workbook
from openpyxl.styles import Alignment, Border, Font, PatternFill, Side
from openpyxl.workbook.defined_name import DefinedName

ROOT = Path(__file__).resolve().parent.parent
OUT = ROOT / "boq" / "CBD-CTSO-Approvals-Agent-BOQ.xlsx"
API = "https://prices.azure.com/api/retail/prices"
REGION = "uaenorth"
TEXT_MODEL = "gpt-5.1"
# Minimum regional Provisioned Managed PTU for gpt-5.1 in UAE North (az cognitiveservices model list, Oct 2026).
TEXT_MODEL_PTU_MIN = 50

# ---------------------------------------------------------------- sizing (inputs, measured usage, derived)
# kind: input (CBD-provided or assumption), measured (from the demo build), derived (formula)
SIZING: list[tuple] = [
    ("section", "Load (from CBD)"),
    ("inv_year", "Invoices per year reaching the CTSO (Thomas)", 180, "invoices / year", "CBD: 170-180 invoices a year; upper bound used", "input"),
    ("inv_day", "Invoices per working day for Thomas (peak)", 2, "invoices / day", "CBD: 2 invoices per day", "input"),
    ("work_days", "Working days per year", 250, "days / year", "UAE Mon-Fri less public holidays", "input"),
    ("inv_month", "Sizing volume: invoices per month", "MAX(inv_year,inv_day*work_days)/12", "invoices / month",
     "Sized for the peak (2/day every working day), which covers 170-180 a year with headroom", "derived"),
    ("days_month", "Working days per month (08:00 digest)", "work_days/12", "days / month", "", "derived"),
    ("safety", "Headroom factor on AI consumption", 1.5, "x", "Longer documents, retries and extra follow-up questions", "input"),

    ("section", f"Text agent - {TEXT_MODEL} (tokens measured 27 Oct 2026 on the build with the 8-point CTSO invoice checklist)"),
    ("txt_in", "Uncached input tokens per invoice review", 14065, "tokens",
     "Measured: review + follow-up + prepare sign-off; worst of 3 invoices (clean, PO mismatch, no-PO email)", "measured"),
    ("txt_cached", "Cached input tokens per invoice review", 45568, "tokens", "Measured (worst case); prompt caching on instructions and tool schemas", "measured"),
    ("txt_out", "Output tokens per invoice review (incl. reasoning)", 2358, "tokens",
     f"Measured (worst case) at reasoning effort low on the demo model; same tokenizer as {TEXT_MODEL}", "measured"),
    ("dig_in", "Uncached input tokens per daily digest", 336, "tokens", "Measured: 'What needs my attention today?' (2 model calls)", "measured"),
    ("dig_cached", "Cached input tokens per daily digest", 5504, "tokens", "Measured", "measured"),
    ("dig_out", "Output tokens per daily digest", 365, "tokens", "Measured", "measured"),

    ("section", "Voice in Teams - gpt-realtime-1.5 (measured 21 and 27 Oct 2026)"),
    ("voice_share", "Share of invoices reviewed by voice", 1.0, "%", "Assume every invoice is discussed by voice (worst case)", "input"),
    ("replies", "Spoken replies per voice review", 6, "replies", "Brief, 2-3 questions, sign-off, confirmation", "input"),
    ("user_s", "Thomas speaking per reply", 10, "seconds", "Push-to-talk question", "input"),
    ("agent_s", "Agent speaking per reply", 10, "seconds", "Measured 6-10 s (replies are 1-2 sentences; detail goes on cards)", "measured"),
    ("ctx_tok", "Preloaded context per reply (queue + review facts + CTSO checklist)", 3300, "text tokens",
     "Measured 3,273-3,330 tokens for 13 items; cached after the first reply", "measured"),
    ("new_txt", "New text per reply (tool results, transcripts)", 150, "text tokens", "Assumption", "input"),
    ("aud_in_rate", "Audio input tokens per second of speech", 10, "tokens / s", "Measured (50 tokens per 5 s)", "measured"),
    ("aud_out_rate", "Audio output tokens per second of speech", 20, "tokens / s", "Measured (201 tokens / 10.1 s, 124 / 6.2 s)", "measured"),
    ("txt_out_ratio", "Transcript text tokens per audio output token", 0.3, "ratio", "Measured (59/201, 40/124)", "measured"),
    ("voice_month", "Voice reviews per month", "inv_month*voice_share", "sessions / month", "", "derived"),
    ("v_txt_in", "Uncached text input per voice review", "ctx_tok+replies*new_txt", "tokens", "", "derived"),
    ("v_txt_cached", "Cached text input per voice review", "(replies-1)*ctx_tok", "tokens", "", "derived"),
    ("v_aud_in", "Audio input per voice review", "replies*user_s*aud_in_rate", "tokens", "", "derived"),
    ("v_aud_cached", "Cached audio input per voice review (conversation history)",
     "replies*(replies-1)/2*(user_s*aud_in_rate+agent_s*aud_out_rate)", "tokens", "", "derived"),
    ("v_aud_out", "Audio output per voice review", "replies*agent_s*aud_out_rate", "tokens", "", "derived"),
    ("v_txt_out", "Text output per voice review", "v_aud_out*txt_out_ratio", "tokens", "", "derived"),
    ("v_user_min", "Thomas's speech transcribed per voice review", "replies*user_s/60", "minutes", "", "derived"),

    ("section", f"Nightly batch agent - proposed design ({TEXT_MODEL} via the Azure OpenAI Batch API, 02:00 Container Apps Job)"),
    ("nb_runs", "Nightly runs per month", "365/12", "runs / month", "Every night, including weekends", "derived"),
    ("nb_pos", "Active POs reviewed per night", 40, "POs", "Technology POs with open balance or service in progress", "input"),
    ("nb_items", "Items reviewed per night", "inv_month*1.5+nb_pos", "items",
     "Open invoices and memos at every approval gate (about 1.5 months of volume in flight) plus active POs", "derived"),
    ("nb_in", "Uncached input tokens per item", 4000, "tokens", "Item facts, check results, PO schedule and history excerpt", "input"),
    ("nb_cached", "Cached input tokens per item", 2000, "tokens", "Shared instructions and finding schema", "input"),
    ("nb_out", "Output tokens per item", 600, "tokens", "Ranked finding with plain-language explanation (JSON)", "input"),
    ("nb_sum_in", "Input tokens for the morning summary per night", 20000, "tokens", "All findings, ranked into the 08:00 digest section", "input"),
    ("nb_sum_out", "Output tokens for the morning summary per night", 1500, "tokens", "", "input"),
    ("nb_job_min", "Job runtime per night", 15, "minutes", "Detectors plus batch submission and collection", "input"),
    ("nb_vcpu", "Job vCPU", 1, "vCPU", "", "input"),
    ("nb_gib", "Job memory", 2, "GiB", "", "input"),

    ("section", "Documents, safety, hosting and operations"),
    ("pages", "Attachment pages analysed per invoice", 11, "pages",
     "Invoice, explanation sheet, SOW payment schedule, LPO approval workflow, acceptance certificate or no-PO email, timesheet", "input"),
    ("cs_records", "Content Safety text records per invoice", 55, "records (1K chars)", "Prompts plus attachment text screened by Prompt Shields", "input"),
    ("hours_month", "Hours per month", 730, "hours", "Azure billing convention", "input"),
    ("sec_month", "Seconds per month", "hours_month*3600", "seconds", "", "derived"),
    ("api_vcpu", "Agent API container vCPU (always on, 1 replica)", 1, "vCPU", "Needed for the proactive 08:00 digest and fast first response", "input"),
    ("api_gib", "Agent API container memory", 2, "GiB", "", "input"),
    ("mcp_apps", "MCP / tool containers (memo portal MCP, check engine)", 2, "apps", "Scale to zero between requests", "input"),
    ("mcp_vcpu", "vCPU per MCP / tool container", 0.5, "vCPU", "", "input"),
    ("mcp_gib", "Memory per MCP / tool container", 1, "GiB", "", "input"),
    ("active_min", "Active compute per invoice", 10, "minutes", "Review, voice session, sign-off", "input"),
    ("dig_active_min", "Active compute per daily digest", 2, "minutes", "", "input"),
    ("active_s", "Active seconds per month", "(inv_month*active_min+days_month*dig_active_min)*60", "seconds", "", "derived"),
    ("cosmos_ru_inv", "Cosmos DB request units per invoice", 2000, "RU", "Audit records, session state", "input"),
    ("cosmos_gb", "Cosmos DB storage", 2, "GB", "Audit trail for several years at this volume", "input"),
    ("blob_gb", "Blob storage (Foundry agent files, batch input/output files)", 6, "GB", "", "input"),
    ("kv_ops", "Key Vault operations per month", 50000, "operations", "Secret reads, sign-off token signing", "input"),
    ("logs_gb", "Log Analytics / Application Insights ingestion", 5, "GB / month", "Traces, gateway and container logs", "input"),
    ("la_actions", "Logic Apps actions per daily digest", 10, "actions", "", "input"),
    ("pe_count", "Private endpoints", 6, "endpoints", "AI Services, AI Search, Cosmos DB, Storage, Key Vault, Container Registry", "input"),
    ("m365_users", "Microsoft 365 Copilot users (Work IQ)", 1, "users", "Thomas; set to 0 if already licensed", "input"),
    ("m365_copilot_price", "Microsoft 365 Copilot list price", 30, "USD / user / month", "List price, annual commitment; confirm with CBD's agreement", "input"),
    ("fx_aed", "USD to AED", 3.6725, "AED per USD", "AED is pegged to the USD", "input"),
]

# ---------------------------------------------------------------- Azure Retail Prices API meters
# key: (productName, meterName, skuName or None, region)
METERS = {
    "txt_in_m": ("Azure OpenAI GPT5", "GPT 5.1 inp Gl 1M Tokens", None, REGION),
    "txt_cached_m": ("Azure OpenAI GPT5", "GPT 5.1 cd inp Gl 1M Tokens", None, REGION),
    "txt_out_m": ("Azure OpenAI GPT5", "GPT 5.1 opt Gl 1M Tokens", None, REGION),
    "batch_in": ("Azure OpenAI GPT5", "GPT 5.1 Batch inp Gl 1M Tokens", None, REGION),
    "batch_cached": ("Azure OpenAI GPT5", "GPT 5.1 Batch cd inp Gl 1M Tokens", None, REGION),
    "batch_out": ("Azure OpenAI GPT5", "GPT 5.1 Batch opt Gl 1M Tokens", None, REGION),
    "rt_txt_in": ("Azure OpenAI Media", "gpt rt 1.5 txt inp Gl 1M Tokens", None, REGION),
    "rt_txt_cached": ("Azure OpenAI Media", "gpt rt 1.5 txt cd inp Gl 1M Tokens", None, REGION),
    "rt_aud_in": ("Azure OpenAI Media", "gpt rt 1.5 aud inp Gl 1M Tokens", None, REGION),
    "rt_aud_cached": ("Azure OpenAI Media", "gpt rt 1.5 aud cd inp Gl 1M Tokens", None, REGION),
    "rt_txt_out": ("Azure OpenAI Media", "gpt rt 1.5 txt opt Gl 1M Tokens", None, REGION),
    "rt_aud_out": ("Azure OpenAI Media", "gpt rt 1.5 aud opt Gl 1M Tokens", None, REGION),
    "whisper": ("Azure OpenAI", "Speech-to-Text-Batch-Whisper-regnl Unit", None, REGION),
    "ptu_regional": ("Azure OpenAI", "Provisioned Managed Regional Unit", None, REGION),
    "search_basic": ("Azure AI Search", "Basic Unit", "Basic", REGION),
    "docint": ("Azure Document Intelligence", "S0 Pre-built Pages", "S0", REGION),
    "safety": ("Content Safety", "Standard Text Records", "Standard", REGION),
    "apim_sv2": ("API Management", "Standard v2 Unit", "Standard v2", REGION),
    "apim_dev": ("API Management", "Developer Unit", "Developer", REGION),
    "logic": ("Logic Apps", "Consumption Built-in Actions", "Consumption", REGION),
    "aca_cpu_active": ("Azure Container Apps", "Standard vCPU Active Usage", "Standard", REGION),
    "aca_cpu_idle": ("Azure Container Apps", "Standard vCPU Idle Usage", "Standard", REGION),
    "aca_mem_active": ("Azure Container Apps", "Standard Memory Active Usage", "Standard", REGION),
    "aca_mem_idle": ("Azure Container Apps", "Standard Memory Idle Usage", "Standard", REGION),
    "acr_premium": ("Container Registry", "Premium Registry Unit", "Premium", REGION),
    "cosmos_ru": ("Azure Cosmos DB serverless", "1M RUs", "RUs", REGION),
    "cosmos_gb": ("Azure Cosmos DB", "Data Stored", "RUs", REGION),
    "blob_hot": ("General Block Blob v2", "Hot LRS Data Stored", "Hot LRS", REGION),
    "kv_ops": ("Key Vault", "Operations", "Standard", REGION),
    "logs": ("Log Analytics", "Analytics Logs Data Ingestion", "Analytics Logs", REGION),
    "pe": ("Virtual Network Private Link", "Standard Private Endpoint", "Standard", "Global"),
}

# Not Azure-metered: (unit price or name of a sizing cell, billing unit, meter label, source)
MANUAL = {
    "foundry_agent": (0, "1 / month", "Included", "Foundry Agent Service: no separate charge; models and tools are billed"),
    "bot_teams": (0, "1 / month", "Standard channel", "Azure Bot Service: Microsoft Teams is a standard channel (no charge)"),
    "erp_mcp": (0, "1 / month", "Included with D365 F&O", "Dynamics 365 ERP MCP server ships with D365 F&O; confirm enablement (Q6)"),
    "graph": (0, "1 / month", "Included with Microsoft 365", "SharePoint memo portal via Microsoft Graph"),
    "m365_copilot": ("m365_copilot_price", "1 user / month", "Microsoft 365 Copilot", "List price; required for Work IQ"),
}

AI, KNOW, CHAN, HOST, DATA, LIC = (
    "1 · AI models (Microsoft Foundry)", "2 · Knowledge, documents & safety", "3 · Channel & integration",
    "4 · Hosting", "5 · Data, security & operations", "6 · Microsoft 365 licence")
CATEGORIES = [AI, KNOW, CHAN, HOST, DATA, LIC]

# (category, item, purpose, price key, qty formula, cost type, notes)
BOQ = [
    (AI, f"{TEXT_MODEL} - input tokens (invoice reviews)", "Reasoning, tool calling and executive briefs", "txt_in_m", "inv_month*txt_in*safety/1000000", "Variable", "Global Standard deployment in the UAE North resource"),
    (AI, f"{TEXT_MODEL} - cached input tokens (invoice reviews)", "Prompt caching of instructions and tool schemas", "txt_cached_m", "inv_month*txt_cached*safety/1000000", "Variable", ""),
    (AI, f"{TEXT_MODEL} - output tokens (invoice reviews)", "Answers, draft comments, reasoning", "txt_out_m", "inv_month*txt_out*safety/1000000", "Variable", ""),
    (AI, f"{TEXT_MODEL} - input tokens (08:00 digest)", "Daily approvals digest", "txt_in_m", "days_month*dig_in*safety/1000000", "Fixed", ""),
    (AI, f"{TEXT_MODEL} - cached input tokens (08:00 digest)", "Daily approvals digest", "txt_cached_m", "days_month*dig_cached*safety/1000000", "Fixed", ""),
    (AI, f"{TEXT_MODEL} - output tokens (08:00 digest)", "Daily approvals digest", "txt_out_m", "days_month*dig_out*safety/1000000", "Fixed", ""),
    (AI, "gpt-realtime-1.5 - text input", "Preloaded queue and review facts for one-turn answers", "rt_txt_in", "voice_month*v_txt_in*safety/1000000", "Variable", "Speech-to-speech voice in Teams; Global Standard"),
    (AI, "gpt-realtime-1.5 - cached text input", "Context reused across replies", "rt_txt_cached", "voice_month*v_txt_cached*safety/1000000", "Variable", ""),
    (AI, "gpt-realtime-1.5 - audio input", "Thomas speaking (push-to-talk)", "rt_aud_in", "voice_month*v_aud_in*safety/1000000", "Variable", ""),
    (AI, "gpt-realtime-1.5 - cached audio input", "Conversation history", "rt_aud_cached", "voice_month*v_aud_cached*safety/1000000", "Variable", ""),
    (AI, "gpt-realtime-1.5 - text output", "Live transcript of the agent's replies", "rt_txt_out", "voice_month*v_txt_out*safety/1000000", "Variable", ""),
    (AI, "gpt-realtime-1.5 - audio output", "Agent voice", "rt_aud_out", "voice_month*v_aud_out*safety/1000000", "Variable", ""),
    (AI, "Whisper - transcription of Thomas's speech", "Transcript shown in Teams and kept in the audit trail", "whisper", "voice_month*v_user_min/60*safety", "Variable", "Regional meter (conservative)"),
    (AI, f"Nightly batch agent - {TEXT_MODEL} Batch input tokens", "Overnight review of every open item and PO (proposed)", "batch_in",
     "nb_runs*(nb_items*nb_in+nb_sum_in)*safety/1000000", "Variable", "Batch API: half the standard token price; results within the batch window"),
    (AI, f"Nightly batch agent - {TEXT_MODEL} Batch cached input tokens", "Shared instructions and finding schema (proposed)", "batch_cached",
     "nb_runs*nb_items*nb_cached*safety/1000000", "Variable", ""),
    (AI, f"Nightly batch agent - {TEXT_MODEL} Batch output tokens", "Ranked findings and the 08:00 summary (proposed)", "batch_out",
     "nb_runs*(nb_items*nb_out+nb_sum_out)*safety/1000000", "Variable", ""),
    (KNOW, "Foundry Agent Service", "Orchestrator + memo / invoice reviewer agents, threads, tracing, evaluations", "foundry_agent", "1", "Fixed", "Billed through the models and tools it uses"),
    (KNOW, "Azure AI Search - Basic (Foundry IQ knowledge base)", "Grounded answers with page citations from guides D1-D3", "search_basic", "hours_month", "Fixed", "1 replica, 1 partition; 3 guides fit easily"),
    (KNOW, "Azure Document Intelligence - S0 prebuilt pages", "Supplier, PO number, amount excl. VAT, currency, schedule lines, acceptance and no-PO approval from attachments", "docint", "inv_month*pages/1000", "Variable", "Content Understanding is not priced in UAE North"),
    (KNOW, "Azure AI Content Safety - Prompt Shields", "Prompt-injection screening of prompts and attachments", "safety", "inv_month*cs_records/1000", "Variable", ""),
    (CHAN, "Azure API Management - Standard v2 (AI gateway, Citadel)", "Entra auth, token quotas, write-tool rate limits, request logging", "apim_sv2", "hours_month", "Fixed", "No incremental cost if CBD's AI landing-zone gateway is reused (see Options)"),
    (CHAN, "Azure Bot Service - Microsoft Teams channel", "Teams app, SSO, proactive digest and Adaptive Cards", "bot_teams", "1", "Fixed", ""),
    (CHAN, "Logic Apps (Consumption) - 08:00 digest schedule", "Triggers the proactive morning digest", "logic", "days_month*la_actions", "Fixed", ""),
    (CHAN, "Dynamics 365 ERP MCP server", "Invoices, POs, history and workflow actions in F&O (as the user)", "erp_mcp", "1", "Fixed", "Existing D365 F&O licences"),
    (CHAN, "Memo portal (SharePoint) via Microsoft Graph", "Memos, LPO lines and attachments", "graph", "1", "Fixed", "Existing Microsoft 365 licences"),
    (HOST, "Container Apps - agent API vCPU (idle, always-on replica)", "Agent API, sign-off gate, Teams bot endpoint", "aca_cpu_idle", "api_vcpu*(sec_month-active_s)", "Fixed", "Consumption plan; monthly free grant not applied"),
    (HOST, "Container Apps - agent API vCPU (active)", "Request processing", "aca_cpu_active", "api_vcpu*active_s", "Variable", ""),
    (HOST, "Container Apps - agent API memory", "Idle and active memory are priced the same", "aca_mem_idle", "api_gib*sec_month", "Fixed", ""),
    (HOST, "Container Apps - MCP and tool services vCPU (scale to zero)", "Memo portal MCP, check engine (31 rules incl. the 8-point CTSO invoice checklist)", "aca_cpu_active", "mcp_apps*mcp_vcpu*active_s", "Variable", ""),
    (HOST, "Container Apps - MCP and tool services memory", "", "aca_mem_active", "mcp_apps*mcp_gib*active_s", "Variable", ""),
    (HOST, "Nightly batch agent - Container Apps Job vCPU", "02:00 scheduled job: detectors, batch submit and collect (proposed)", "aca_cpu_active",
     "nb_runs*nb_job_min*60*nb_vcpu", "Fixed", "Jobs are billed at the active rate while running"),
    (HOST, "Nightly batch agent - Container Apps Job memory", "(proposed)", "aca_mem_active", "nb_runs*nb_job_min*60*nb_gib", "Fixed", ""),
    (HOST, "Azure Container Registry - Premium", "Images for the agent and MCP services; private link", "acr_premium", "365/12", "Fixed", "Premium is required for private endpoints"),
    (DATA, "Azure Cosmos DB (serverless) - request units", "Decision audit trail, session state", "cosmos_ru", "(inv_month*cosmos_ru_inv+days_month*500)/1000000", "Variable", ""),
    (DATA, "Azure Cosmos DB - storage", "Immutable decision records", "cosmos_gb", "cosmos_gb", "Fixed", ""),
    (DATA, "Azure Storage - Blob Hot LRS", "Foundry agent files", "blob_hot", "blob_gb", "Fixed", ""),
    (DATA, "Azure Key Vault - Standard operations", "Sign-off token signing key, configuration", "kv_ops", "kv_ops/10000", "Fixed", ""),
    (DATA, "Log Analytics / Application Insights - ingestion", "Foundry tracing, gateway and container logs", "logs", "logs_gb", "Fixed", "5 GB free allowance not applied"),
    (DATA, "Private endpoints", "Private access to every data and AI service", "pe", "pe_count*hours_month", "Fixed", "Data processed charges are negligible at this volume"),
    (LIC, "Microsoft 365 Copilot (Work IQ)", "Thomas's mail, meetings, chats and files as context in the brief", "m365_copilot", "m365_users", "Fixed", "Only if Thomas is not already licensed"),
]

UNIT_LABEL = {"1M": "1M tokens", "1 Hour": "hour", "1 Second": "vCPU-second", "1 GiB Second": "GiB-second", "1K": "1,000",
              "10K": "10,000", "1 GB/Month": "GB-month", "1/Day": "day", "1 GB": "GB", "1": "action", "1/Hour": "PTU-hour"}

NAVY, INK, MUTED = "0F2244", "111827", "6B7280"
HEAD = PatternFill("solid", fgColor=NAVY)
SECTION = PatternFill("solid", fgColor="E8ECF5")
INPUT = PatternFill("solid", fgColor="FFF4CC")
MEASURED = PatternFill("solid", fgColor="E3F2FD")
TOTAL = PatternFill("solid", fgColor="DDE4F3")
THIN = Side(style="thin", color="D5D9E2")
BOX = Border(top=THIN, bottom=THIN, left=THIN, right=THIN)
USD, AED = '"$"#,##0.00', '"AED "#,##0.00'
USD0, AED0 = '"$"#,##0', '"AED "#,##0'


def fetch(key: str) -> dict:
    product, meter, sku, region = METERS[key]
    f = f"armRegionName eq '{region}' and productName eq '{product}' and meterName eq '{meter}' and priceType eq 'Consumption'"
    if sku:
        f += f" and skuName eq '{sku}'"
    url, params, items = API, {"$filter": f, "currencyCode": "USD"}, []
    while url:
        r = httpx.get(url, params=params, timeout=60)
        r.raise_for_status()
        body = r.json()
        items += body.get("Items", [])
        url, params = body.get("NextPageLink"), None
    # Free-grant tiers are skipped so the estimate stays conservative.
    paid = sorted((i for i in items if i["retailPrice"] > 0), key=lambda i: i.get("tierMinimumUnits", 0))
    if not paid:
        raise SystemExit(f"No retail price found for {key}: {f}")
    return paid[0]


def head(ws, row: int, labels: list[str], widths: list[int] | None = None) -> None:
    for c, label in enumerate(labels, 1):
        cell = ws.cell(row, c, label)
        cell.fill, cell.font, cell.border = HEAD, Font(bold=True, color="FFFFFF"), BOX
        cell.alignment = Alignment(vertical="center", wrap_text=True)
    if widths:
        for c, w in enumerate(widths, 1):
            ws.column_dimensions[chr(64 + c)].width = w


def main() -> None:
    retrieved = dt.datetime.now(dt.timezone.utc)
    prices = {k: fetch(k) for k in METERS}
    env: dict[str, float] = {}
    fns = {"MAX": max, "MIN": min, "__builtins__": {}}

    wb = Workbook()
    summary = wb.active
    summary.title = "Summary"
    boq, sizing, options, src = wb.create_sheet("BOQ"), wb.create_sheet("Sizing"), wb.create_sheet("Options"), wb.create_sheet("Price sources")

    # ---------------- Sizing
    head(sizing, 1, ["Parameter", "Value", "Unit", "Basis / source"], [58, 16, 22, 90])
    r = 2
    for row in SIZING:
        if row[0] == "section":
            for c in range(1, 5):
                sizing.cell(r, c).fill = SECTION
            sizing.cell(r, 1, row[1]).font = Font(bold=True, color=NAVY)
            r += 1
            continue
        name, label, value, unit, basis, kind = row
        sizing.cell(r, 1, label)
        cell = sizing.cell(r, 2)
        if kind == "derived":
            cell.value = f"={value}"
            env[name] = eval(value, fns, env)
        else:
            cell.value = value
            env[name] = value
            cell.fill = INPUT if kind == "input" else MEASURED
            cell.font = Font(color="1F4E9E")
        cell.number_format = "0%" if unit == "%" else ("#,##0.00##" if isinstance(env[name], float) and env[name] % 1 else "#,##0")
        sizing.cell(r, 3, unit).font = Font(color=MUTED)
        sizing.cell(r, 4, basis).font = Font(color=MUTED)
        wb.defined_names[name] = DefinedName(name, attr_text=f"Sizing!$B${r}")
        r += 1
    r += 1
    sizing.cell(r, 1, "Yellow = input you can change · Blue = measured on the demo build · White = calculated").font = Font(italic=True, color=MUTED)
    sizing.freeze_panes = "A2"

    # ---------------- BOQ
    cols = ["#", "Category", "Item", "Azure meter / SKU", "Purpose in the solution", "Billing unit", "Unit price (USD)",
            "Quantity / month", "Monthly (USD)", "Annual (USD)", "Monthly (AED)", "Annual (AED)", "Cost type", "Region", "Notes"]
    head(boq, 1, cols, [5, 30, 50, 38, 48, 14, 15, 16, 15, 15, 16, 16, 11, 12, 48])
    boq.row_dimensions[1].height = 32
    totals = {c: 0.0 for c in CATEGORIES}
    fixed = variable = 0.0
    for i, (cat, item, purpose, key, qty, ctype, notes) in enumerate(BOQ, 1):
        r = i + 1
        if key in METERS:
            p = prices[key]
            price, unit, meter = p["retailPrice"], UNIT_LABEL.get(p["unitOfMeasure"], p["unitOfMeasure"]), f'{p["productName"]} · {p["meterName"]}'
            region = "UAE North" if p["armRegionName"] == REGION else p["armRegionName"]
        else:
            price, unit, meter, source = MANUAL[key]
            region = "n/a"
            notes = notes or source
        unit_price = env[price] if isinstance(price, str) else price
        q = eval(qty, fns, env)
        monthly = unit_price * q
        totals[cat] += monthly
        if ctype == "Fixed":
            fixed += monthly
        else:
            variable += monthly
        values = [i, cat, item, meter, purpose, unit, f"={price}" if isinstance(price, str) else price, f"={qty}",
                  f"=G{r}*H{r}", f"=I{r}*12", f"=I{r}*fx_aed", f"=J{r}*fx_aed", ctype, region, notes]
        for c, v in enumerate(values, 1):
            cell = boq.cell(r, c, v)
            cell.border = BOX
            cell.alignment = Alignment(vertical="top", wrap_text=c in (3, 4, 5, 15))
        boq.cell(r, 7).number_format = '"$"#,##0.00####'
        boq.cell(r, 8).number_format = "#,##0.00##"
        for c, fmt in ((9, USD), (10, USD), (11, AED), (12, AED)):
            boq.cell(r, c).number_format = fmt
    last = len(BOQ) + 1
    tr = last + 1
    boq.cell(tr, 3, "Total - production (monthly / annual)").font = Font(bold=True)
    for c, col in ((9, "I"), (10, "J"), (11, "K"), (12, "L")):
        cell = boq.cell(tr, c, f"=SUM({col}2:{col}{last})")
        cell.font, cell.fill, cell.number_format = Font(bold=True), TOTAL, USD0 if c < 11 else AED0
    boq.freeze_panes = "D2"
    boq.auto_filter.ref = f"A1:O{last}"

    # ---------------- Options
    head(options, 1, ["Option", "Monthly (USD)", "Annual (USD)", "Annual (AED)", "Effect", "When to choose it"], [52, 16, 16, 18, 52, 70])
    ai_sum = f"SUMIF(BOQ!$B$2:$B${last},\"{AI}\",BOQ!$I$2:$I${last})"
    voice_sum = f"SUMIFS(BOQ!$I$2:$I${last},BOQ!$C$2:$C${last},\"gpt-realtime*\")+SUMIFS(BOQ!$I$2:$I${last},BOQ!$C$2:$C${last},\"Whisper*\")"
    text_sum = f"SUMIFS(BOQ!$I$2:$I${last},BOQ!$C$2:$C${last},\"{TEXT_MODEL}*\")"
    nightly_sum = f"SUMIFS(BOQ!$I$2:$I${last},BOQ!$C$2:$C${last},\"Nightly batch agent*\")"
    apim_row = next(i for i, b in enumerate(BOQ, 2) if b[3] == "apim_sv2")
    ptu, ptu_min = prices["ptu_regional"]["retailPrice"], TEXT_MODEL_PTU_MIN
    nonprod = (f"=hours_month*{prices['apim_dev']['retailPrice']}+hours_month*{prices['search_basic']['retailPrice']}"
               f"+pe_count*hours_month*{prices['pe']['retailPrice']}+1*{prices['logs']['retailPrice']}+0.2*{ai_sum}")
    opts = [
        ("A. Reuse CBD's existing AI gateway (APIM)", f"=-BOQ!I{apim_row}", "Removes the API Management line",
         "CBD's AI landing zone already runs an APIM AI gateway (Citadel) that this agent can be published behind."),
        (f"B. In-region inference: {TEXT_MODEL} on regional PTU in UAE North", f"={ptu_min}*{ptu}*hours_month-({text_sum})",
         f"Replaces {TEXT_MODEL} pay-as-you-go with the minimum {ptu_min} PTU at ${ptu}/PTU-hour",
         "Only if CBD policy forbids Global Standard processing. Global Standard keeps data at rest in UAE North but may process "
         "prompts in any Azure geography. PTU reservations reduce this materially. gpt-realtime has no in-region option, so voice would be turned off (option C)."),
        ("C. Text-only Teams (no voice)", f"=-({voice_sum})", "Removes gpt-realtime-1.5 and transcription",
         "If speech-to-speech is not approved or not needed; briefs and sign-off cards still work in Teams."),
        ("D. Non-production environment (Dev / UAT)", nonprod, "Adds APIM Developer, AI Search Basic, private endpoints, 1 GB logs, 20% of production AI usage",
         "Recommended for the bank's change process; Container Apps scale to zero and the registry is shared."),
        ("E. Defer the nightly batch agent to phase 2", f"=-({nightly_sum})", "Removes the Batch API tokens and the 02:00 job",
         "If CBD wants to start with the CTSO review only. The nightly agent is read-only and can be added later without changing the approval flow."),
    ]
    for i, (name, monthly, effect, when) in enumerate(opts, 2):
        options.cell(i, 1, name).font = Font(bold=True)
        options.cell(i, 2, monthly).number_format = USD
        options.cell(i, 3, f"=B{i}*12").number_format = USD0
        options.cell(i, 4, f"=C{i}*fx_aed").number_format = AED0
        options.cell(i, 5, effect)
        options.cell(i, 6, when)
        for c in range(1, 7):
            options.cell(i, c).alignment = Alignment(vertical="top", wrap_text=True)
            options.cell(i, c).border = BOX
    options.cell(len(opts) + 3, 1, "Negative = saving against the production BOQ; positive = additional cost.").font = Font(italic=True, color=MUTED)

    # ---------------- Price sources
    head(src, 1, ["Key", "Service", "Product", "SKU", "Meter", "Unit of measure", "Unit price (USD)", "Region", "Effective from", "Retrieved (UTC)"],
         [16, 22, 30, 22, 44, 16, 16, 14, 22, 22])
    for i, (k, p) in enumerate(prices.items(), 2):
        for c, v in enumerate([k, p["serviceName"], p["productName"], p["skuName"], p["meterName"], p["unitOfMeasure"],
                               p["retailPrice"], p["armRegionName"], p["effectiveStartDate"][:10], retrieved.strftime("%Y-%m-%d %H:%M")], 1):
            src.cell(i, c, v).border = BOX
        src.cell(i, 7).number_format = '"$"#,##0.00####'
    n = len(prices) + 3
    src.cell(n, 1, f"Source: Azure Retail Prices API ({API}), currency USD, priceType Consumption (pay-as-you-go retail list). "
                   "Excludes EA / MACC discounts and taxes.").font = Font(italic=True, color=MUTED)
    for j, (k, (price, unit, label, note)) in enumerate(MANUAL.items(), n + 2):
        src.cell(j, 1, k)
        src.cell(j, 2, label)
        src.cell(j, 5, note)
        src.cell(j, 7, f"={price}" if isinstance(price, str) else price).number_format = '"$"#,##0.00'

    # ---------------- Summary
    summary.sheet_view.showGridLines = False
    for col, w in zip("ABCDEF", [52, 18, 18, 20, 20, 60]):
        summary.column_dimensions[col].width = w
    summary["A1"] = "CBD · CTSO Approvals Agent - Bill of Quantities (production)"
    summary["A1"].font = Font(bold=True, size=16, color=NAVY)
    summary["A2"] = (f"Microsoft Foundry on Azure, UAE North · Azure retail list prices (USD, pay-as-you-go) retrieved "
                     f"{retrieved:%d %b %Y} · AED at the 3.6725 peg")
    summary["A2"].font = Font(color=MUTED)

    summary["A4"] = "Load basis"
    summary["A4"].font = Font(bold=True, color=NAVY, size=12)
    basis = [("Invoices reaching Thomas (CBD)", "170-180 / year"), ("Invoices per working day for Thomas (CBD)", "=inv_day"),
             ("Sizing volume (peak every working day)", "=inv_month*12"), ("Sizing volume per month", "=inv_month"),
             ("Invoice controls (CBD CTSO mandatory requirements)", "8 requirements · 13 checks"),
             ("Nightly batch agent (proposed design)", "Included · 02:00 daily · Batch API")]
    for i, (k, v) in enumerate(basis, 5):
        summary.cell(i, 1, k)
        c = summary.cell(i, 2, v)
        c.number_format, c.alignment = "#,##0", Alignment(horizontal="right")

    r0 = 12
    summary.cell(r0, 1, "Production run cost by area").font = Font(bold=True, color=NAVY, size=12)
    head(summary, r0 + 1, ["Area", "Monthly (USD)", "Annual (USD)", "Monthly (AED)", "Annual (AED)", "What drives it"])
    drivers = {AI: "Tokens per invoice review, voice minutes and the nightly batch run", KNOW: "AI Search Basic is the fixed part",
               CHAN: "API Management Standard v2 (AI gateway)", HOST: "One always-on agent container",
               DATA: "Private endpoints and log ingestion", LIC: "One Microsoft 365 Copilot user"}
    for i, cat in enumerate(CATEGORIES, r0 + 2):
        summary.cell(i, 1, cat)
        summary.cell(i, 2, f'=SUMIF(BOQ!$B$2:$B${last},A{i},BOQ!$I$2:$I${last})').number_format = USD
        summary.cell(i, 3, f"=B{i}*12").number_format = USD0
        summary.cell(i, 4, f"=B{i}*fx_aed").number_format = AED
        summary.cell(i, 5, f"=C{i}*fx_aed").number_format = AED0
        summary.cell(i, 6, drivers[cat]).font = Font(color=MUTED)
        for c in range(1, 7):
            summary.cell(i, c).border = BOX
    tr = r0 + 2 + len(CATEGORIES)
    summary.cell(tr, 1, "Total production").font = Font(bold=True)
    for c, col in ((2, "B"), (3, "C"), (4, "D"), (5, "E")):
        cell = summary.cell(tr, c, f"=SUM({col}{r0 + 2}:{col}{tr - 1})")
        cell.font, cell.fill, cell.border = Font(bold=True), TOTAL, BOX
        cell.number_format = USD if c in (2,) else (USD0 if c == 3 else (AED if c == 4 else AED0))
    summary.cell(tr, 1).fill = TOTAL

    k = tr + 2
    summary.cell(k, 1, "Unit economics").font = Font(bold=True, color=NAVY, size=12)
    fixed_f = f'SUMIF(BOQ!$M$2:$M${last},"Fixed",BOQ!$I$2:$I${last})'
    var_f = f'SUMIF(BOQ!$M$2:$M${last},"Variable",BOQ!$I$2:$I${last})'
    econ = [("Fixed platform cost per month", f"={fixed_f}", USD), ("Volume-driven cost per month", f"={var_f}", USD),
            ("Volume-driven cost per invoice (AI, documents, safety, compute)", f"={var_f}/inv_month", USD),
            ("All-in cost per invoice at the sizing volume", f"=C{tr}/(inv_month*12)", USD)]
    for i, (label, f, fmt) in enumerate(econ, k + 1):
        summary.cell(i, 1, label)
        summary.cell(i, 2, f).number_format = fmt
        summary.cell(i, 4, f"=B{i}*fx_aed").number_format = AED

    s = k + len(econ) + 2
    summary.cell(s, 1, "Annual cost at other volumes").font = Font(bold=True, color=NAVY, size=12)
    head(summary, s + 1, ["Scenario", "Invoices / year", "Annual (USD)", "Annual (AED)", "", "Note"])
    scen = [("CBD estimate (upper bound)", "=inv_year", "Expected load"),
            ("Sizing volume (2 / working day)", "=inv_month*12", "This BOQ"),
            ("Full CTSO queue (memos + invoices, scope §2.3)", 3060, "If memos and all CTSO invoices move to the agent")]
    for i, (label, n_inv, note) in enumerate(scen, s + 2):
        summary.cell(i, 1, label)
        summary.cell(i, 2, n_inv).number_format = "#,##0"
        summary.cell(i, 3, f"=({fixed_f})*12+({var_f})/inv_month*B{i}").number_format = USD0
        summary.cell(i, 4, f"=C{i}*fx_aed").number_format = AED0
        summary.cell(i, 6, note).font = Font(color=MUTED)
        for c in range(1, 7):
            summary.cell(i, c).border = BOX

    nr = s + 2 + len(scen) + 1
    summary.cell(nr, 1, "Notes and exclusions").font = Font(bold=True, color=NAVY, size=12)
    notes = [
        "Usage per invoice is measured on the demo build (text agent and Teams voice), not guessed; a 1.5x headroom factor is applied to all AI consumption.",
        "Scope includes CBD's CTSO invoice approval requirements: vendor, amount excluding VAT, currency, workflow incl. C-level by threshold, PO match "
        "(invoice = D365 = LPO workflow) or approved no-PO email, PO balance, contract and payment terms (schedule, milestones, acceptance), "
        "supporting documents. These need no extra Azure services; they add document pages and tokens per invoice, measured on 27 Oct 2026.",
        f"Models: {TEXT_MODEL} and gpt-realtime-1.5 are deployable in the UAE North resource as Global Standard (pay-as-you-go). Data at rest stays in UAE North; "
        "prompts may be processed in any Azure geography. For strictly in-region processing see Options B and C.",
        "Fixed platform costs dominate at 170-500 invoices a year; AI consumption per invoice is cents. Reusing CBD's AI gateway (Option A) removes most of the fixed cost.",
        "Nightly batch agent (proposed design): a read-only 02:00 Container Apps Job reviews every open item at every gate and all active POs "
        "(PO over-commitment and run-rate, contracts ending without renewal, wrong-PO billing, duplicates across POs, SLA risk) and explains findings "
        f"with {TEXT_MODEL} through the Azure OpenAI Batch API at half the standard token price. Option E defers it.",
        "Excluded: implementation services, Azure support plan, shared landing-zone services (hub network, firewall, ExpressRoute, DNS, Defender for Cloud, Sentinel), "
        "existing Microsoft 365 / Teams and D365 F&O licences, UAE VAT, and any EA / MACC discount.",
        "Free grants (Container Apps monthly grant, 5 GB Log Analytics allowance, free pricing tiers) are not applied, so the estimate is conservative.",
        "Retail list prices change; re-run scripts/build_boq.py to refresh them. Change volumes and assumptions on the Sizing sheet.",
    ]
    for i, t in enumerate(notes, nr + 1):
        summary.cell(i, 1, f"• {t}").alignment = Alignment(wrap_text=True, vertical="top")
        summary.merge_cells(start_row=i, start_column=1, end_row=i, end_column=6)
        summary.row_dimensions[i].height = 32

    wb.calculation.fullCalcOnLoad = True
    OUT.parent.mkdir(exist_ok=True)
    wb.save(OUT)

    total = sum(totals.values())
    print(f"Saved {OUT.relative_to(ROOT)}  (prices retrieved {retrieved:%Y-%m-%d %H:%M} UTC)")
    print(f"Sizing volume: {env['inv_month']:.1f} invoices/month ({env['inv_month'] * 12:.0f}/year)")
    for cat in CATEGORIES:
        print(f"  {cat:<40} ${totals[cat]:>10,.2f}/month")
    print(f"  {'TOTAL':<40} ${total:>10,.2f}/month  ${total * 12:,.0f}/year  AED {total * 12 * env['fx_aed']:,.0f}/year")
    print(f"  Fixed ${fixed:,.2f}/month · variable ${variable:,.2f}/month · ${variable / env['inv_month']:.3f} per invoice")


if __name__ == "__main__":
    main()
