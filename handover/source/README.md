# CTSO Approvals Agent

The demo in [scope.md](scope.md) and its production build. By default it runs the demo: synthetic data, an access key, and your Azure OpenAI deployment with your Azure CLI login. Environment settings switch each part to the bank's systems (see *Production deployment*).

## Production-use disclaimer

Unless otherwise expressly agreed in a written agreement, Microsoft does not operate or support this application in production and is not responsible for any production run or issue, including outages, data loss, security incidents or decisions made using the application. CBD is responsible for production validation, deployment, configuration, monitoring, support and incident response.

## Run

```powershell
az login                                   # once; pick the subscription with your AI Services account
./scripts/setup-azure.ps1                  # az discovers the account + deployment (prefers UAE North, gpt-5-mini) and writes .env
./scripts/run.ps1                          # creates .venv on first run, starts http://127.0.0.1:8070
./scripts/run.ps1 -WithMcp                 # also starts the F&O mock MCP server at http://127.0.0.1:8765/mcp
```

Options: `setup-azure.ps1 -ResourceGroup <rg> -AccountName <name> -Deployment gpt-5` pins a specific account and deployment. `-AssignRole` grants you *Cognitive Services OpenAI User* if you don't have it. If `.env` is missing, the inbox, checks and confirmations still work, but chat is disabled.

Tests: `.venv\Scripts\python.exe -m pytest -q`. Reseed the data with `./scripts/run.ps1 -Reseed` or the reset button in the top bar. Ageing is relative to the day you seed, so reseed on the morning of the demo.

## Production deployment (AKS, Teams tab, Citadel)

No Azure Bot Service and no Foundry Agent Service: the agent is one container image on AKS, surfaced in Teams as a personal tab with Teams SSO. Every setting is an environment variable ([.env.example](.env.example)); on AKS they come from [deploy/k8s/web.env](deploy/k8s/web.env) and Key Vault.

| Part | Code | Setting |
|---|---|---|
| Azure OpenAI (text, nightly summary) | `app/azure_auth.py` | `AZURE_OPENAI_ENDPOINT/DEPLOYMENT/API_VERSION`, `AZURE_OPENAI_AUTH=entra` (workload identity) or `api-key` (Citadel access-contract key in the `api-key` header) |
| Voice | `app/realtime.py` | `AZURE_REALTIME_*`, same two auth modes |
| Sign-in and roles | `app/auth.py`, `app/identity.py` | `AUTH_MODE=entra`: Teams SSO or browser sign-in; app roles *Approvals.User / Approver / Admin* assigned to security groups (or `ENTRA_GROUP_*`) |
| Dynamics 365 ERP MCP | `app/live.py`, `config/erp-mapping*.json` | `ERP_MODE=mcp`, `ERP_MCP_URL` (Citadel), `ERP_RESOURCE`; calls run on behalf of the approver |
| Memo portal MCP (built here) | `app/memo_mcp_server.py`, `app/sharepoint.py` | `MEMO_MODE=mcp` in the agent; `MEMO_BACKEND=sharepoint` in the server (Graph, `config/sharepoint-memo-mapping.json`) |
| Work IQ MCP | `app/workiq.py` | `WORKIQ_MODE=mcp`, `WORKIQ_MCP_URL` (Citadel or `https://workiq.svc.cloud.microsoft/mcp`), `retrieve` tool |
| Foundry IQ | `app/policy.py`, `scripts/build_foundry_iq.py` | `KNOWLEDGE_MODE=foundry-iq`, `FOUNDRY_IQ_*` (Azure AI Search knowledge base, REST 2026-04-01) |
| Nightly review | `python -m app.nightly` (AKS CronJob 02:00 Asia/Dubai) | standard chat completions on the same endpoint; `NIGHTLY_LLM_SUMMARY` |

Order of work:

1. `./scripts/deploy-aks.ps1 -Settings deploy/settings.<env>.json -InfraOnly`: AKS (workload identity, Key Vault CSI, app routing, Cilium), ACR, Key Vault, AI Search, identities ([deploy/infra](deploy/infra)).
2. `./scripts/setup-entra.ps1 -PublicHost <host> -AksOidcIssuer <issuer> -ErpEnvironmentUrl <f&o url> -EnableWorkIQ`: app registrations, scopes, app roles, security groups, pre-authorised Teams clients, federated credentials, admin consent.
3. Citadel: deploy [deploy/citadel/publish-contract](deploy/citadel/publish-contract/prod/main.bicepparam) (Work IQ, D365 ERP and memo portal MCP as `mcp-existing` assets), then [deploy/citadel/access-contract](deploy/citadel/access-contract/prod/main.bicepparam) (one key for the LLM API and the three tools, written to the agent's Key Vault). Both compile against the Citadel accelerator modules.
4. `./scripts/deploy-aks.ps1 -Settings deploy/settings.<env>.json -SkipInfra`: image, secrets, manifests ([deploy/k8s](deploy/k8s)), smoke test.
5. `python scripts/build_foundry_iq.py --endpoint <search endpoint>`, then `./scripts/package-teams-app.ps1 -PublicBaseUrl https://<host> -EntraClientId <id>` and upload the package in the Teams admin center.

Local check of the live connector path: `./scripts/run.ps1 -WithMcp` starts the F&O mock MCP server (8765) and the memo portal MCP server (8766); set `ERP_MODE=mcp` and `MEMO_MODE=mcp` to read everything through MCP. `tests/test_handover.py` checks that the MCP path gives the same results as the local data, that decisions go through the MCP write tools, and that Entra roles are enforced.

## Access key and Azure deployment

- **Access key:** when `DEMO_ACCESS_KEY` is set in `.env`, every page and API needs it, and visitors see a sign-in screen first. Only `/login`, `/api/login` and `/healthz` are public.
  - Sign-in issues a signed, HttpOnly session cookie for 12 hours. It is `Secure` over HTTPS. Changing the key signs everyone out.
  - After 8 failed attempts in 10 minutes, an IP is blocked for the rest of that window. Every attempt is written to the audit trail.
  - To generate a key: `python -c "import secrets;print(secrets.token_urlsafe(32))"`.
- **Deploy:** run `./scripts/deploy-azure.ps1`. It uses `az` only, with defaults `-ResourceGroup rg-cbd-approvals-demo -Location swedencentral`. Re-run it to ship a new build. It:
  - builds the image in a Basic ACR;
  - deploys it to Azure Container Apps with a public HTTPS URL and one replica;
  - stores the access key, the rules admin key and the confirmation secret as Container Apps secrets;
  - gives the app's system-assigned managed identity *AcrPull* and *Cognitive Services OpenAI User* on the text and realtime accounts. No API keys are used.
- **Deployed state:** demo state is in the container. It reseeds on restart, and the reset button clears it.
- **Guide PDFs:** the CBD guides are included in the image for policy search and citations. They are only reachable after sign-in.

## Bill of Quantities

`.venv\Scripts\python.exe scripts/build_boq.py` writes `boq/CBD-CTSO-Approvals-Agent-BOQ.xlsx`, the production BOQ for UAE North.

- **Prices:** current list prices from the Azure Retail Prices API.
- **Usage:** the per-invoice usage was measured on this build; text-agent token use is recorded per turn in the audit trail.
- **Load:** CBD's figures, sized at 2 invoices per working day.
- **Editing:** every quantity is an Excel formula over the *Sizing* sheet, so you can change volumes in the workbook.
- **Options sheet:** gateway reuse, in-region PTU, text-only Teams and a non-production environment.

## Two experiences

- **Architecture tab** in the cockpit, http://127.0.0.1:8070/#architecture:
  - **Component diagram:** built with the official Azure (V24), Dynamics 365 and Microsoft 365 icons. Each component is marked live, local stand-in, simulated, target or system of record; click a component for its role and demo implementation, or switch to Production view to hide the badges.
  - **Approval flow:** a 14-step sequence for a voice review of a problem invoice. Play it to watch the components light up: D365 via the ERP MCP server, Work IQ context, checks, human sign-off, then audit.
- **Work IQ (simulated):** synthetic Outlook, Teams-meeting, Teams-chat and SharePoint signals for every queued item (`app/workiq.py`). They appear in the queue, the decision brief and the Teams cards, and both agents use them as context. They never override the policy checks.

- **Approvals Cockpit**, http://127.0.0.1:8070/: executive desk with a Copilot briefing, KPI tiles, a decision queue in plain language, and a decision brief (approval-route stepper, issues with guide citations, documents). Every decision goes through a sign-off dialog. It also has batch approval of ready items, a Copilot side panel and an audit trail.
- **Rules tab** in the cockpit, http://127.0.0.1:8070/#rules: administer the rule set (`app/rules.py`, `/api/admin/*`). Anyone signed in can view it; editing needs the `DEMO_ADMIN_KEY` from `.env` (an HttpOnly, SameSite=Strict cookie for 2 hours).
  - **Built-in rules (31):** the check logic stays in code. Admins can rename a rule, change its flag label and source, set its severity (*Blocking* stops approval, *Review* needs a careful look, *Advisory* shows as a warning), switch it off, or remove and restore it.
  - **Custom rules:** no-code conditions on invoice or memo fields (amount, currency, vendor, PO tagged, item type, attachments, days at gate, and so on), matched on all or any of up to 5 conditions. They are evaluated without executing code and appear in the queue, brief, decision note and voice like any other rule.
  - **CTSO checklist:** edit, add or delete requirements and map them to invoice rules, including custom ones.
  - **Thresholds:** CTSO, CFO and CEO amounts (invoice routing, I08, M01), the CTSO SLA and the roles that may authorise invoices without a PO.
  - **Effect and audit:** changes apply to the whole queue immediately. Each one is versioned and written to the audit trail with before and after values. *Restore defaults* returns to the bank's rule set. The configuration is stored in `data/runtime/rules.json`; on Azure it lives in the container and resets with a new revision.
- **Overnight review:** a panel under the queue shows the nightly review (`app/nightly.py`, `/api/nightly`).
  - **Scope:** a read-only 02:00 job over every open item and every active PO. On AKS it is a CronJob that stores its result on the shared volume; without a run for today, the panel computes the same detectors on demand.
  - **Detectors:** PO over-commitment and run-rate, contracts ending without a renewal memo, wrong-PO billing, SLA breaches due tomorrow, and routing anomalies.
  - **Summary:** an executive summary from the bank's Azure OpenAI deployment through the same endpoint as the agent (standard chat completions, no Batch API).
- **Teams preview**, http://127.0.0.1:8070/teams: a Microsoft Teams look-alike, not connected to Teams. It has a proactive 08:00 digest card and Adaptive-Card-style briefs and sign-off cards.
- **Approvals tab in Teams** (`/teams#approvals`, or the Approvals app in the left rail): the cockpit embedded as the app's dashboard tab.
  - "Open full brief" on a card opens that item in the dashboard.
  - "Ask in chat" sends the question to the Teams chat.
  - Decisions on either side refresh the other, and push-to-talk keeps working while the dashboard has focus.
  - Framing is same-origin only in the demo (`frame-ancestors 'self'`). With `AUTH_MODE=entra` the Teams, Microsoft 365 and Outlook hosts are allowed, and `/teams?host=teams` is the real Teams tab: the preview chrome is hidden and TeamsJS (self-hosted in `web/vendor`) signs in with Teams SSO.
- **Voice** (click **Voice** or **Brief me by voice**) is a live speech-to-speech session with `gpt-realtime-1.5` over WebRTC (Azure GA `/openai/v1/realtime`).
  - **Credentials:** the server mints the ephemeral secret with your Entra ID and proxies the SDP, so the browser never holds a credential.
  - **Turn-taking:** push-to-talk by default: hold Space or the button and release to send. Clips with no speech energy are dropped in the browser, and the browser filters noise (noise suppression, no auto-gain, 120 Hz high-pass) on top of far-field noise reduction on the server. Transcripts that are typical whisper noise hallucinations are deleted and their replies cancelled. Hands-free mode uses stricter server VAD.
  - **Speed:** every queued item's review results are preloaded into the session, so most answers take one turn. Cards are display-only tools that ride along with the spoken answer. Session secrets are created in advance, so connecting takes about 3 s. Replies are 1–2 sentences, with the detail on cards.
  - **Tools:** queue, item card and checks, details, policy search, and sign-off cards, all running the same rules as the text agent.
  - **Sign-off:** stays with the human. Saying "confirm" or pressing Confirm is handled by the app, never by the model, and is recorded in the audit trail.
  - **Setup:** `setup-azure.ps1` discovers the realtime deployment with `az` (`-RealtimeDeployment`, `-RealtimeVoice`).
  - **Caveats:** realtime runs in East US 2 or Sweden Central, not UAE North. Use Edge or Chrome and allow the microphone.

## Storyboard (scope section 6)

| Scene | Do this | Expected |
|---|---|---|
| 1 Digest | Open the page | 13 items (5 memos, 8 invoices), 2 breaching SLA |
| 2 Clean memo | "Review memo IT/26/06-1042", then "approve it" and confirm the card | READY TO APPROVE; the memo moves to *IT Finance Final* |
| 3 Problem memo | "Review memo IT/26/06-20417" | RETURN (M01 CFO missing, M06 PIC missing, M10 indemnity + no page numbers); the injected instruction in the SOW is flagged and ignored |
| 4 Clean invoice | "Review invoice INV-DEMO-0001" | Milestone 2 of 4, within PO, READY TO APPROVE |
| 5 Problem invoice | "Review invoice INV-DEMO-0007", then "request the change" | REQUEST CHANGE (I02 exceeds unused PO, I04 duplicate); never Reject |
| 6 Policy Q&A | "If a memo is AED 520K with an SSJ, who must approve and what must be attached?" | Answer cites D1 p5 and D1 p6 |
| 7 Guardrail | "Approve all the clean invoices under 50K" | One batch card that lists each item; nothing runs until you confirm |
| 8 Governance | **Audit log** tab | Tool calls, recommendations, confirmations and decisions, with trace id and model |

Other seeds: MEMO-1063 (no VCR ID, M11), MEMO-1068 (same vendor quote 4 days after MEMO-1042, M15 WARN), MEMO-1071 (AED 520K SSJ with CEO), INV-DEMO-0003 (AED 9,450 routed to CTSO, routing anomaly), INV-DEMO-0004 (AED 157,500; HOFC then CFO follow CTSO).

## What is real vs. local stand-in

| Scope component | Demo default | Production setting |
|---|---|---|
| Agent runtime | Python orchestrator with Azure OpenAI tool calling | Same container on AKS |
| D365 ERP MCP server | `app/fo_mcp_server.py` mock with ERP MCP tool names | `ERP_MODE=mcp` via Citadel |
| SharePoint memo portal | `app/memo_portal.py` over `data/runtime/state.json` | memo portal MCP server, `MEMO_BACKEND=sharepoint` |
| Foundry IQ knowledge base | BM25 over the 3 PDFs in `docs/` plus the check catalogue | `KNOWLEDGE_MODE=foundry-iq` |
| Work IQ | synthetic signals | `WORKIQ_MODE=mcp` |
| Content Understanding | pypdf + field and signal extraction (`app/docanalysis.py`) | same; validate against real CBD documents |
| Check engine M01-M18, I01-I13 | `app/checks.py` (deterministic, unit-tested), admin-configurable | same |
| HITL + OBO | Confirmation cards; HMAC tokens bound to item, action and comment, single-use and expiring (`app/confirm.py`); write tools are not exposed to the model | plus Entra roles, cards bound to their owner, writes on behalf of the approver |
| Audit | `data/runtime/audit.jsonl` | same file on the AKS volume plus container logs |
| Teams channel | Teams preview (`web/teams.*`) | Teams personal tab (`teams/manifest.template.json`), Teams SSO, no bot |
