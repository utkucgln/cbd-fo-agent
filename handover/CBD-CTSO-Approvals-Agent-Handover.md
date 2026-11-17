# CTSO Approvals Agent: Technical Handover

| | |
|---|---|
| Customer | Commercial Bank of Dubai (CBD), Technology |
| Solution | CTSO Approvals Agent: memo/LPO and Dynamics 365 vendor invoice review at the CTSO gate |
| Document version | 1.0 (draft for review) |
| Date | 2 November 2026 |
| Prepared by | Microsoft |
| Audience | CBD Technology: AI platform team (Citadel), Azure platform team, Microsoft 365 / Entra administrators, Dynamics 365 F&O team, memo portal (SharePoint) owners, security, operations |
| Code | This repository. Entry point for deployment: `scripts/deploy-aks.ps1` |

## Production-use disclaimer

Unless otherwise expressly agreed in a written agreement, Microsoft does not operate or support this application in production and is not responsible for any production run or issue, including outages, data loss, security incidents or decisions made using the application. CBD is responsible for production validation, deployment, configuration, monitoring, support and incident response.

---

## Contents

1. [Executive summary](#1-executive-summary)
2. [What is handed over](#2-what-is-handed-over)
3. [Architecture](#3-architecture)
4. [Requirements traceability](#4-requirements-traceability)
5. [Repository map](#5-repository-map)
6. [Identity, access and security groups](#6-identity-access-and-security-groups)
7. [Azure OpenAI configuration](#7-azure-openai-configuration)
8. [Work IQ: configuration in the CBD tenant](#8-work-iq-configuration-in-the-cbd-tenant)
9. [Dynamics 365 ERP MCP server](#9-dynamics-365-erp-mcp-server)
10. [Memo portal MCP server](#10-memo-portal-mcp-server)
11. [Foundry IQ knowledge base](#11-foundry-iq-knowledge-base)
12. [Citadel AI hub onboarding](#12-citadel-ai-hub-onboarding)
13. [Deployment to AKS](#13-deployment-to-aks)
14. [Microsoft Teams app (no bot)](#14-microsoft-teams-app-no-bot)
15. [Operations](#15-operations)
16. [Testing and acceptance](#16-testing-and-acceptance)
17. [Known limitations, risks and open items](#17-known-limitations-risks-and-open-items)
18. [Action plan and owners](#18-action-plan-and-owners)
19. [Appendix A: configuration reference](#appendix-a-configuration-reference)
20. [Appendix B: interfaces and tool contracts](#appendix-b-interfaces-and-tool-contracts)
21. [Appendix C: command reference](#appendix-c-command-reference)

---

## 1. Executive summary

The CTSO Approvals Agent pre-reviews every item waiting for the CTSO in two approval chains: memos/LPOs in the memo portal (SharePoint) and vendor invoices in Dynamics 365 Finance and Operations (F&O). For each item it runs the bank's approval rules (31 deterministic checks from the Memo and LPO Issuance guide, the Invoice Approval guide and the Memo Portal guide), adds context from the approver's own Microsoft 365 (Work IQ), answers policy questions with page citations (Foundry IQ), and prepares the decision. The CTSO signs every decision explicitly; the agent never approves on its own.

The production design agreed with CBD:

- **Runtime:** one container image on **Azure Kubernetes Service (AKS)**. No Foundry Agent Service and no Azure Bot Service.
- **Channel:** a **Microsoft Teams personal tab** with Teams single sign-on (SSO), plus the same experience in the browser.
- **Models:** the **Azure OpenAI endpoint provided by CBD**, configured entirely through environment settings, directly or through the **Citadel AI gateway**. The nightly review uses the same endpoint (standard chat completions; no Batch API).
- **Tools:** three MCP servers, each published and governed through **Citadel**: the Microsoft **Work IQ MCP** server, the Microsoft **Dynamics 365 ERP MCP** server, and a **memo portal MCP** server built for this solution.
- **Knowledge:** a **Foundry IQ** knowledge base on Azure AI Search, built from the CBD guides.
- **Access:** Microsoft Entra ID app roles assigned to **three security groups** (users, approvers, rules administrators). Every action on F&O, SharePoint and Microsoft 365 runs **on behalf of the signed-in approver**.

Status at handover: the code, infrastructure-as-code, Kubernetes manifests, Teams package, Entra setup script and Citadel contracts are complete and tested locally (57 automated tests; the live connector path verified end to end over MCP against stand-in servers). Deployment into the CBD environment and integration with the live F&O environment, the memo portal site and Work IQ are the next phase (section 18).

---

## 2. What is handed over

| Deliverable | Location | State |
|---|---|---|
| Self-contained source snapshot (application, UI, configuration templates, deployment assets, tests, documentation and guides) | `handover/source/` | Copy of the repository's runnable project files at handover |
| Application (agent, check engine, cockpit, Teams tab, voice) | `app/`, `web/` | Complete, tested |
| Memo portal MCP server (new) | `app/memo_mcp_server.py`, `app/sharepoint.py`, `config/sharepoint-memo-mapping.json` | Complete; SharePoint column mapping to be confirmed with the portal owners |
| D365 ERP MCP connector | `app/live.py`, `config/erp-mapping.d365.example.json` | Complete; F&O entity and action mapping to be completed in the F&O sandbox |
| Work IQ MCP connector | `app/workiq.py` | Complete; needs tenant enablement (section 8) |
| Foundry IQ builder and client | `scripts/build_foundry_iq.py`, `app/policy.py` | Complete |
| Nightly review job | `app/nightly.py`, `deploy/k8s/nightly-cronjob.yaml` | Complete |
| Entra ID setup (apps, roles, groups, consent, federation) | `scripts/setup-entra.ps1` | Complete; to be run by a CBD administrator |
| Azure infrastructure (Bicep) | `deploy/infra/` | Complete; compiles; parameters to be set by CBD |
| Kubernetes manifests (kustomize) | `deploy/k8s/` | Complete; renders |
| Deployment script | `scripts/deploy-aks.ps1`, `deploy/settings.example.json` | Complete |
| Citadel publish and access contracts | `deploy/citadel/` | Complete; compiled against the Citadel accelerator modules |
| Teams app package | `teams/`, `scripts/package-teams-app.ps1` | Complete |
| Automated tests | `tests/` (57 tests) | Passing |
| Demo configuration (synthetic data, Container Apps) | `scripts/run.ps1`, `scripts/deploy-azure.ps1` | Kept for demos and training |
| Bill of quantities | `boq/` | **Needs update** for AKS, no Bot Service and no Batch API (section 17) |

The repository root is the working project; `handover/source/` is a standalone copy of those files for transfer. From `handover/source/`, follow its `README.md` to install dependencies and run or test the app. It includes the policy PDFs in `docs/`, but not local `.env` credentials, virtual environments, caches or generated `data/` state. Copy `.env.example` to `.env` and supply environment-specific settings; demo state and synthetic attachments are generated by `app/seed.py` on first run.

---

## 3. Architecture

### 3.1 Component view

```mermaid
flowchart LR
  subgraph Users
    CTSO[CTSO and delegates]
  end
  subgraph M365[Microsoft 365]
    Teams[Teams personal tab<br/>Teams SSO]
    WorkIQ[Work IQ MCP<br/>workiq.svc.cloud.microsoft]
    SP[Memo portal<br/>SharePoint lists + library]
  end
  subgraph Entra[Microsoft Entra ID]
    Apps[App registrations<br/>app roles + security groups]
  end
  subgraph AKS[AKS - CBD spoke]
    Web[approvals-web<br/>agent, checks, UI, voice]
    Memo[memo-mcp<br/>memo portal MCP server]
    Job[nightly-review<br/>CronJob 02:00]
    Vol[(Azure Files<br/>rules, audit, nightly)]
  end
  subgraph Citadel[Citadel AI hub - APIM]
    LLMAPI[LLM API]
    MCPWIQ[mcp/workiq-mcp]
    MCPERP[mcp/d365-erp-mcp]
    MCPMEMO[mcp/memo-portal-mcp]
  end
  AOAI[CBD Azure OpenAI<br/>text model]
  RT[Azure OpenAI realtime<br/>voice]
  Search[Azure AI Search<br/>Foundry IQ]
  KV[Key Vault]
  FO[Dynamics 365 F&O<br/>ERP MCP server]

  CTSO --> Teams --> Web
  Teams -. SSO token .-> Apps
  Web --> LLMAPI --> AOAI
  Web --> RT
  Web --> Search
  Web --> MCPWIQ --> WorkIQ
  Web --> MCPERP --> FO
  Web --> MCPMEMO --> Memo --> SP
  Job --> LLMAPI
  Job --> MCPERP
  Job --> MCPMEMO
  Web --- Vol
  Job --- Vol
  Web -. secrets .- KV
  Memo -. secrets .- KV
```

### 3.2 Runtime components

| Component | Kubernetes object | Image entry point | Notes |
|---|---|---|---|
| Web app and agent | `Deployment/approvals-web` (1 replica), `Service`, public `Ingress` | `uvicorn app.main:app` | Cockpit, Teams tab, chat agent, voice session broker, rules administration, audit |
| Memo portal MCP server | `Deployment/memo-mcp` (2 replicas), `Service`, internal `Ingress`, `PodDisruptionBudget` | `python -m app.memo_mcp_server` | Stateless; reached only by Citadel over the internal ingress |
| Nightly review | `CronJob/nightly-review` (02:00 Asia/Dubai) | `python -m app.nightly` | Read-only; writes `nightly.json` to the shared volume |
| Shared data | `PersistentVolumeClaim/approvals-data` (Azure Files, private endpoint) | | Rules, audit trail, nightly result, attachment cache |
| Secrets | `SecretProviderClass` (Key Vault CSI) | | Confirmation signing key, Citadel key, optional API keys |

All containers run as non-root (UID 10001) with a read-only root file system, all Linux capabilities dropped and the `restricted` Pod Security Standard enforced on the namespace. Network policies allow ingress only from the application routing controllers.

### 3.3 Request flow: reviewing and signing an invoice

1. The CTSO opens the **Approvals** tab in Teams. TeamsJS obtains an SSO token for the agent app (`access_as_user`) and the page exchanges it for a session (`POST /api/auth/teams`).
2. The agent reads the queue. With live connectors, it calls the D365 ERP MCP server and the memo portal MCP server through Citadel, each with an **on-behalf-of (OBO) token** for the signed-in user plus the Citadel access-contract key. F&O and SharePoint apply the user's own permissions.
3. For the selected item the agent runs the check engine, retrieves Work IQ context (OBO token for Work IQ) and Foundry IQ passages, and calls Azure OpenAI to write the brief.
4. When the CTSO asks to act, the agent can only **prepare a sign-off card**. Write tools are never exposed to the model.
5. The CTSO confirms. The app (not the model) checks that the user holds the **Approver** role and owns the card, mints a single-use token bound to the item, action and comment, and calls the write tool: `api_invoke_action` on the ERP MCP server, or `memo_workflow_action` on the memo portal MCP server. F&O executes the workflow action as the CTSO. The memo portal records the decision and its own workflow routes the memo.
6. Every step is written to the audit trail with the user, trace ID and model.

### 3.4 Data residency

| Data | Where it is processed or stored |
|---|---|
| F&O and memo portal business data | Stays in F&O and SharePoint; read per request; attachments of pending items cached on the AKS volume (CBD region) |
| Prompts and completions | CBD's Azure OpenAI deployment (region of CBD's choice; UAE North for the text model in the demo) |
| Voice | Azure OpenAI realtime deployment. `gpt-realtime` is not offered in UAE North; the demo used East US 2 / Sweden Central. CBD to confirm acceptability or keep voice disabled |
| Microsoft 365 context | Work IQ, within the Microsoft 365 boundary, with the user's permissions. Billing and processing per the Copilot privacy terms |
| Audit, rules, nightly results | Azure Files share in the CBD subscription (private endpoint) |

---

## 4. Requirements traceability

| # | CBD requirement | How it is met | Where |
|---|---|---|---|
| R1 | Azure Bot Service is not approved; deploy to AKS and embed in Teams | Teams **personal tab** (no bot) served from AKS; Teams SSO; Teams, Microsoft 365 and Outlook hosts allowed in `frame-ancestors` | `teams/`, `deploy/k8s/`, `app/main.py`, `web/shared.js` |
| R2 | AKS instead of Foundry Agent Service | Agent orchestration runs in the app container (Python, Azure OpenAI tool calling) | `app/agent.py`, `deploy/` |
| R3 | Azure OpenAI configuration configurable in env | Endpoint, deployment, API version, auth mode (`entra` or `api-key`), token scope, realtime settings, nightly deployment | `app/config.py`, `app/azure_auth.py`, Appendix A |
| R4 | No OpenAI Batch API; use the provided Azure OpenAI endpoint | Nightly summary uses standard chat completions on the same endpoint and auth | `app/nightly.py` |
| R5 | Work IQ configuration explained in detail for the CBD tenant | Section 8 | This document, `scripts/setup-entra.ps1 -EnableWorkIQ` |
| R6 | Work IQ MCP created and onboarded to Citadel | `workiq-mcp` asset in the publish contract; agent calls `retrieve` with OBO | `deploy/citadel/`, `app/workiq.py` |
| R7 | Dynamics 365 ERP MCP server created and onboarded to Citadel | ERP MCP enabled in F&O (section 9); `d365-erp-mcp` asset; agent connector with mapping | `deploy/citadel/`, `app/live.py`, `config/erp-mapping*.json` |
| R8 | Foundry IQ built | Index, knowledge source and knowledge base built by script; agent uses retrieve API | `scripts/build_foundry_iq.py`, `app/policy.py` |
| R9 | Memo portal MCP built | New MCP server with SharePoint (Graph) backend, Entra token validation, decision write | `app/memo_mcp_server.py`, `app/sharepoint.py` |
| R10 | Security group configuration | Three security groups mapped to app roles; assignment required; role checks in the API | `scripts/setup-entra.ps1`, `app/auth.py`, section 6 |
| R11 | Code ready for handover | Tests, lock file, IaC, scripts, README, this document | Repository |

---

## 5. Repository map

| Path | Purpose |
|---|---|
| `app/main.py` | FastAPI app: pages, REST API, sign-in middleware, role checks, security headers |
| `app/agent.py` | Text agent: instructions, tools, tool-calling loop, per-user conversations |
| `app/realtime.py` | Voice: realtime session configuration, server-side WebRTC negotiation, voice tools |
| `app/checks.py`, `app/rules.py` | Check engine (M01-M18, I01-I13) and admin-configurable rule set |
| `app/services.py` | Application services used by the API, agent and voice |
| `app/confirm.py` | Human-in-the-loop sign-off cards and single-use, item-bound tokens |
| `app/auth.py`, `app/identity.py`, `app/access.py` | Entra ID validation, sessions, app roles and OBO; demo access key |
| `app/azure_auth.py` | Azure credentials (workload identity, managed identity, CLI) and Azure OpenAI clients |
| `app/mcp_client.py` | MCP client (streamable HTTP) with OBO token and Citadel key headers |
| `app/live.py` | Live data view over the ERP MCP and memo portal MCP servers |
| `app/workiq.py` | Work IQ (simulated or MCP `retrieve`) |
| `app/policy.py` | Policy knowledge (local BM25 or Foundry IQ) |
| `app/nightly.py` | Nightly review detectors, summary and job entry point |
| `app/memo_mcp_server.py`, `app/sharepoint.py` | Memo portal MCP server and its SharePoint backend |
| `app/fo.py`, `app/fo_mcp_server.py`, `app/memo_portal.py`, `app/seed.py` | Demo stand-ins and synthetic data |
| `config/` | ERP and SharePoint mappings |
| `web/` | Cockpit, Teams tab, rules administration, architecture view; `web/vendor/MicrosoftTeams.min.js` (TeamsJS 2.47.0, self-hosted) |
| `teams/` | Teams manifest template and icons |
| `deploy/infra/` | Bicep for AKS, ACR, Key Vault, AI Search, identities, role assignments |
| `deploy/k8s/` | Kubernetes manifests (kustomize) and settings templates |
| `deploy/citadel/` | Citadel publish and access contracts |
| `scripts/` | Setup, deployment, packaging, Foundry IQ build, local run |
| `tests/` | Unit and integration tests |
| `requirements.txt`, `requirements.lock`, `requirements-dev.txt` | Runtime dependencies, pinned tested versions, test tools |

---

## 6. Identity, access and security groups

### 6.1 App registrations

`scripts/setup-entra.ps1` creates or updates two single-tenant app registrations. It is idempotent and writes `deploy/entra.outputs.json` (IDs only, no secrets).

| | CBD CTSO Approvals | CBD Memo Portal MCP |
|---|---|---|
| Used by | Web app, Teams tab, nightly job | Memo portal MCP server |
| Application ID URI | `api://<public-host>/<client-id>` (Teams SSO format) | `api://<client-id>` |
| Exposed scope | `access_as_user` | `Memos.ReadWrite` (admin consent) |
| App roles | `Approvals.User`, `Approvals.Approver`, `Approvals.Admin` (users/groups) | `Memos.Read.All` (applications; nightly job) |
| Pre-authorised clients | Teams desktop/mobile `1fec8e78-bce4-4aaf-ab1b-5451cc387264`, Teams web `5e3ce6c0-2b1f-4285-8d4b-75ee78787346`, Microsoft 365 and Outlook clients | CBD CTSO Approvals (for OBO without extra consent) |
| Delegated permissions requested | Microsoft Graph `User.Read`; Memo Portal MCP `Memos.ReadWrite`; Work IQ `WorkIQAgent.Ask`; Dynamics ERP `mcp.tools` | Microsoft Graph `Sites.ReadWrite.All` (delegated) |
| Application permissions | Memo Portal MCP `Memos.Read.All` | Microsoft Graph `Sites.Selected` |
| Redirect URI | `https://<public-host>/auth/callback` (browser sign-in) | none |
| Credential | **Federated credential** for the AKS service account `approvals-web` (no secret) | Federated credential for `memo-mcp` |
| Token version | v2 | v2 |
| Assignment required | Yes: only members of the three groups can sign in | n/a |

Delegated permissions never exceed what the user can already do: F&O applies the user's security roles, SharePoint the user's site permissions, Work IQ the user's Microsoft 365 permissions.

### 6.2 Security groups and roles

| Security group (default name) | App role | Can |
|---|---|---|
| `SG-CTSO-Approvals-Users` | `Approvals.User` | Open the dashboard and Teams tab, read briefs, chat and talk to the agent, ask policy questions |
| `SG-CTSO-Approvals-Approvers` | `Approvals.Approver` | Everything above, plus prepare and **sign** decisions, and read the audit trail. CTSO and formal delegates only |
| `SG-CTSO-Approvals-Admins` | `Approvals.Admin` | Read everything, change the rule set, CTSO checklist and thresholds (all changes versioned and audited) |

Notes:

- Pass existing group IDs with `-UsersGroupId`, `-ApproversGroupId`, `-AdminsGroupId` if CBD manages the groups elsewhere (for example, through Entra ID Governance access packages).
- Assigning groups to app roles requires Microsoft Entra ID P1 or higher.
- Alternative without app-role assignment: set the group object IDs in `ENTRA_GROUP_USERS`, `ENTRA_GROUP_APPROVERS`, `ENTRA_GROUP_ADMINS` and enable the groups claim on the app registration. App roles are recommended because they avoid group-claim overage for users in many groups.
- Approver rights in the app do not replace F&O workflow assignment: F&O still checks that the user is the assignee of the CTSO work item.
- Teams availability of the app should be limited to the same groups (section 14).

### 6.3 How the app enforces access

| Control | Implementation |
|---|---|
| Token validation | Signature (tenant JWKS), issuer (v1 or v2), audience (client ID or Application ID URI), expiry, tenant ID, delegated scope `access_as_user` (`app/auth.py`) |
| Sessions | Server-side, expire with the access token; cookie `HttpOnly; Secure; SameSite=None; Partitioned` so it works in the Teams iframe. Every API call may also carry the Teams SSO token as a Bearer token |
| Role checks | Approver role for creating and confirming sign-off cards; Admin role for rule changes; Approver or Admin for the audit trail |
| Card ownership | A sign-off card can only be confirmed by the user who created it |
| Write tokens | HMAC-signed, single-use, 10-minute tokens bound to item, action and comment. The memo portal MCP server verifies them again |
| Model isolation | Write tools are never offered to the model; document content is treated as data (prompt-injection signals are flagged) |
| Framing | `frame-ancestors 'self' teams.microsoft.com *.teams.microsoft.com *.cloud.microsoft *.office.com *.microsoft365.com outlook.office.com outlook.office365.com` when `AUTH_MODE=entra` |
| Transport | HTTPS at the ingress; HSTS; memo MCP only on an internal ingress with TLS |
| Secrets | Key Vault through the CSI driver; workload identity for Azure services; no secrets in images or manifests |

### 6.4 Workload identities

| Kubernetes service account | User-assigned managed identity (Azure resources) | App registration (OBO / app-only) |
|---|---|---|
| `cbd-approvals/approvals-web` (web and nightly job) | `id-<prefix>-<env>-web`: Key Vault Secrets User, Search Index Data Reader, optionally Cognitive Services OpenAI User | CBD CTSO Approvals |
| `cbd-approvals/memo-mcp` | `id-<prefix>-<env>-memo-mcp`: Key Vault Secrets User | CBD Memo Portal MCP |

Both trust the AKS OIDC issuer with audience `api://AzureADTokenExchange`. The managed identities' federated credentials are created by Bicep; the app registrations' federated credentials by `setup-entra.ps1 -AksOidcIssuer`.

---

## 7. Azure OpenAI configuration

All model settings are environment variables. They are set in `deploy/settings.<env>.json`, rendered into the `approvals-web-config` ConfigMap, and the keys (if any) come from Key Vault.

### 7.1 Options

| Option | Settings | When |
|---|---|---|
| **A. Through Citadel (recommended)** | `AZURE_OPENAI_ENDPOINT=https://<citadel-gateway>/` (the LLM API base), `AZURE_OPENAI_AUTH=api-key`, key in Key Vault secret `citadel-api-key` or `azure-openai-api-key` | Default for CBD: governance, quotas and usage reporting in the hub |
| B. Directly with Entra ID | `AZURE_OPENAI_ENDPOINT=https://<account>.openai.azure.com/` or `.cognitiveservices.azure.com/`, `AZURE_OPENAI_AUTH=entra`, Bicep parameter `openAiResourceId` to grant *Cognitive Services OpenAI User* | If a model is not yet behind the gateway |
| C. Directly with a key | `AZURE_OPENAI_AUTH=api-key`, key in `azure-openai-api-key` | Not recommended |

Other settings: `AZURE_OPENAI_DEPLOYMENT` (deployment name, or model alias when the gateway routes by model), `AZURE_OPENAI_API_VERSION` (default `2025-04-01-preview`), `AZURE_OPENAI_TOKEN_SCOPE` (default `https://cognitiveservices.azure.com/.default`; change if the gateway validates another audience), `AGENT_REASONING_EFFORT` (default `low`).

The app sends the key in the `api-key` header, which is what the Citadel access contract issues. Verify with the Citadel team which API path and API version the gateway exposes for chat completions with tools (`/openai/deployments/{deployment}/chat/completions`).

### 7.2 Model requirements

- A chat model with function (tool) calling and `reasoning_effort` support (the demo used `gpt-5-mini`; `gpt-5.1` was sized in the BOQ).
- Throughput: the agent runs up to 12 model calls per turn; a review usually takes 3 to 6 calls. Size TPM for the CTSO and delegates at peak (see the BOQ sizing sheet).

### 7.3 Voice (optional)

| Setting | Value |
|---|---|
| `AZURE_REALTIME_ENDPOINT` | Azure OpenAI account with a `gpt-realtime-1.5` deployment |
| `AZURE_REALTIME_DEPLOYMENT`, `AZURE_REALTIME_VOICE`, `AZURE_REALTIME_TRANSCRIBE_MODEL` | `gpt-realtime-1.5`, `marin`, `whisper-1` |
| `AZURE_REALTIME_AUTH` | `entra` (recommended) or `api-key` |

The server mints an ephemeral client secret (`/openai/v1/realtime/client_secrets`) and negotiates WebRTC (`/openai/v1/realtime/calls`); the browser never holds a credential. The audio then flows directly between the browser and Azure OpenAI over WebRTC, so voice is **not** routed through Citadel. Leave `AZURE_REALTIME_ENDPOINT` empty to disable voice.

### 7.4 Nightly review

`python -m app.nightly` (CronJob) re-runs the checks and five portfolio detectors, then, when `NIGHTLY_LLM_SUMMARY=true`, asks `NIGHTLY_DEPLOYMENT` (default: the agent deployment) for a three-sentence executive summary with a normal chat completion on the same endpoint and auth. If the summary call fails the findings are still stored and the error is recorded in `summaryError`.

---

## 8. Work IQ: configuration in the CBD tenant

Work IQ gives the agent the approver's own Microsoft 365 context (mail, meetings, Teams chats, files) about an item, for example a vendor's email withdrawing a duplicate invoice. The agent uses the **Work IQ MCP server** (`https://workiq.svc.cloud.microsoft/mcp`) and its **`retrieve`** tool, always with the **signed-in user's delegated token**. It never sees content the user cannot already see, and its output is context only: it never changes the recommendation, which comes from the policy checks.

### 8.1 What the agent sends and receives

- **Request** (per item, when a brief is opened): `retrieve` with `query` = "Recent emails, meetings, Teams chats and files about {vendor} {reference} ({title}): approvals, corrections, acceptance, disputes...", `strategy=grounding`, `capabilities` = `Email`, `Meetings`, `TeamsMessages`, `OneDriveAndSharePoint`.
- **Response**: `structuredContent["application/vnd.ms-workiq.retrieval"]` with grounding Markdown and `retrievalHits`. The app shows up to six sources (title, author, time, link) and passes the grounding text to the model.
- Queue rows do not call Work IQ (cost and latency). Results are cached per user and item for 10 minutes.
- The agent uses `retrieve` only. It does not use `ask`, `fetch` or any write tool.

### 8.2 Prerequisites

| # | Prerequisite | Who | Notes |
|---|---|---|---|
| 1 | Copilot Credits usage-based billing activated, with an Azure subscription as billing method | Global or Billing administrator | Microsoft 365 admin center > **Copilot** > **Cost Management** > **Get started**. Work IQ API is billed in Copilot Credits |
| 2 | A spending policy that includes **Work IQ API**, scoped to the approvals security groups | AI administrator (edit) / Global or Billing administrator (create) | Microsoft 365 Copilot licences and Copilot Retrieval API pay-as-you-go do **not** configure this automatically |
| 3 | Work IQ enabled in the tenant (service principal) | Global administrator, one time | Step 8.3.1 |
| 4 | Admin consent for `WorkIQAgent.Ask` on the CBD CTSO Approvals app | Global or Privileged Role administrator | Step 8.3.2 |
| 5 | Work IQ MCP policy reviewed in the Microsoft 365 admin center | AI / Copilot administrator | Step 8.3.4 |
| 6 | Users have mailboxes and SharePoint/OneDrive in the tenant; content indexed for Microsoft 365 | M365 team | Retrieval follows the tenant's index and residency |

### 8.3 Step by step

**8.3.1 Enable Work IQ in the tenant (one time).** Creates the Work IQ service principal (application ID `fdcc1f02-fc51-4226-8753-f668596af7f7`) so apps can request tokens for it.

```powershell
az login --tenant <cbd-tenant-id>
az ad sp create --id fdcc1f02-fc51-4226-8753-f668596af7f7
# A "conflict / already exists" error means it is already enabled.
```

`scripts/setup-entra.ps1 -EnableWorkIQ` performs this step if it is missing. Alternative: Graph Explorer, `POST https://graph.microsoft.com/v1.0/servicePrincipals` with body `{"appId":"fdcc1f02-fc51-4226-8753-f668596af7f7"}`.

**8.3.2 Grant the delegated permission.** `setup-entra.ps1 -EnableWorkIQ` adds the delegated permission **`WorkIQAgent.Ask`** (resource `api://workiq.svc.cloud.microsoft`, permission ID `0b1715fd-f4bf-4c63-b16d-5be31f9847c2`) to *CBD CTSO Approvals* and grants admin consent. It requires admin consent. To do it manually: Entra admin center > App registrations > CBD CTSO Approvals > API permissions > Add a permission > APIs my organization uses > search "Work IQ" > Delegated > `WorkIQAgent.Ask` > Grant admin consent for CBD.

**8.3.3 Set up Copilot Credits billing and the spending policy.**

1. Microsoft 365 admin center > **Copilot** > **Cost Management** > **Get started** (first time) and choose the billing Azure subscription.
2. **Configuration** > **+ Add spending policy** > scope **Identity** > **Specific groups**: `SG-CTSO-Approvals-Users`, `SG-CTSO-Approvals-Approvers` (and Admins if they use the agent).
3. **Agents and services**: select **Work IQ API**; turn off auto-apply of new services if CBD wants strict control.
4. Set a monthly limit and alerts (for example 80% and 100%) and review.

Allow time for the policy to apply before testing.

**8.3.4 Review the Work IQ MCP policy.** Microsoft 365 admin center > **Agents** > **Tools** > **Work IQ MCP** > **Policy**. The policy layer evaluates every MCP request and blocks create, update, delete and action operations by default; the agent only reads (`retrieve`), so the default is appropriate. Policy changes can take up to 24 hours to apply. If the Work IQ MCP entry is missing, check step 8.3.1.

**8.3.5 Publish Work IQ MCP in Citadel** (section 12): asset `workiq-mcp` with backend `https://workiq.svc.cloud.microsoft/mcp`, `authType: 'none'` so the user's Work IQ token passes through unchanged.

**8.3.6 Configure the agent.**

| Setting | Value |
|---|---|
| `WORKIQ_MODE` | `mcp` |
| `WORKIQ_MCP_URL` | `https://<citadel-gateway>/mcp/workiq-mcp` (or `https://workiq.svc.cloud.microsoft/mcp` directly) |
| `WORKIQ_SCOPE` | `api://workiq.svc.cloud.microsoft/WorkIQAgent.Ask` (default) |
| `CITADEL_API_KEY` | from Key Vault (`citadel-api-key`) |

### 8.4 Validation

1. Sign in to the Teams tab as a member of the approvers group.
2. Open a brief for an item where the user has related email. The section **Work context from your Microsoft 365** shows the source **Work IQ** with sources and links.
3. Audit trail and container logs show no `connector_error`.
4. Token check (troubleshooting): the OBO token must have `aud` = Work IQ resource and `scp` containing `WorkIQAgent.Ask`.
5. Optional direct test with an MCP client: `tools/list` on the Work IQ endpoint must list `retrieve`.

### 8.5 Troubleshooting

| Symptom | Likely cause | Fix |
|---|---|---|
| `AADSTS65001` / consent required in the error | Admin consent missing for `WorkIQAgent.Ask` | Step 8.3.2 |
| `AADSTS650052` / resource not found | Work IQ service principal missing | Step 8.3.1 |
| 401 from the gateway | Citadel key missing or product does not include `workiq-mcp` | Access contract (section 12) |
| 401 from Work IQ through the gateway | The gateway validates or strips `Authorization` | Keep JWT validation off on this product; `authType: 'none'` |
| 403 / billing or policy error | No spending policy with Work IQ API for the user, or budget reached | Step 8.3.3 |
| Empty results | Content not indexed, user has no access, or policy blocks the path | Check with a known email; check the MCP policy |

### 8.6 Data handling

Work IQ retrieval runs in the user's context and respects Microsoft 365 permissions, sensitivity labels and information barriers. Processing follows the Microsoft Copilot privacy and data-handling commitments and the tenant's data residency configuration. Work IQ is a public HTTPS service: the AKS egress (or the Citadel gateway) must be allowed to reach `workiq.svc.cloud.microsoft` and `login.microsoftonline.com`. The agent stores no Work IQ content beyond the 10-minute in-memory cache and the text that goes into the model prompt.

---

## 9. Dynamics 365 ERP MCP server

The Dynamics 365 ERP MCP server is part of F&O. It is not deployed by this solution; it is **enabled** in the CBD environment, **published** through Citadel and **called** by the agent as the signed-in user.

### 9.1 Enable in F&O

| # | Step | Where |
|---|---|---|
| 1 | Confirm the version: 10.0.47, or 10.0.46 PQU-2, or 10.0.45 PQU-7 or later. Environment must be Tier 2+ or a Unified Developer Environment (not a cloud-hosted environment) | LCS / PPAC |
| 2 | Feature **Dynamics 365 ERP Model Context Protocol server** is enabled | System administration > Workspaces > Feature management |
| 3 | Add the **CBD CTSO Approvals** client ID with **Allowed = true** | System administration > Setup > **Allowed MCP clients** |
| 4 | For the nightly job (no user): add the same client ID and map it to a **read-only service user** | System administration > Setup > **Microsoft Entra ID applications** |
| 5 | Assign the **System agent** role to the service user (licence exemption for agent identities), plus a read-only role covering vendor invoices, purchase orders and workflow history | System administration > Users |

Endpoint: `https://<environment>.operations.dynamics.com/mcp`. Token scope: `https://<environment>.operations.dynamics.com/.default` (delegated permission **Dynamics ERP > `mcp.tools`**, added by `setup-entra.ps1 -ErpEnvironmentUrl`).

The **static** ERP MCP server (13 fixed tools) retires on 1 October 2026. This solution uses the dynamic server: data tools (`data_find_entities`, `data_get_entity_metadata`, ...), form tools and action tools (`api_find_actions`, `api_invoke_action`).

### 9.2 Mapping F&O to the agent

The agent reads vendors, purchase orders, vendor invoices, workflow work items and invoice attachments, and calls two workflow actions. The mapping is data, not code: `config/erp-mapping.d365.json` (start from `config/erp-mapping.d365.example.json`). The deployment script refuses `ERP_MODE=mcp` without this file.

| Agent field group | Example entity in the template | Status |
|---|---|---|
| Vendors | `VendorsV2` | Standard: verify field names |
| Purchase orders | `PurchaseOrderHeadersV2` plus CBD fields (memo ID, approved/used/remaining amount, service period) | Standard entity, **CBD extension fields needed** |
| Vendor invoices | `VendorInvoiceHeaders` plus CBD fields (net, VAT, total, service period, milestone, workflow status) | Standard entity, **CBD extension fields needed** |
| Workflow work items | `CBDVendorInvoiceWorkflowItems` | **New CBD read-only entity** over the workflow tables (step, sequence, assignee, status, dates) |
| Attachments | `CBDVendorInvoiceAttachments` (+ download) | **CBD**: confirm against "Files with Dynamics 365 ERP MCP" |
| Approve | `CBDVendInvoiceWorkflowApprove` | **New CBD AI tool class** (`ICustomAPI`) |
| Request change | `CBDVendInvoiceWorkflowRequestChange` | **New CBD AI tool class**. Invoices are never rejected |

Mapping rules:

- `find.args` must match the `data_find_entities` input schema returned by `tools/list` in the CBD environment (argument names and filter style; `filterStyle: odata` builds `Field eq 'value'` filters). From 10.0.48, `data_find_entities_sql` replaces the OData variant.
- `entities.*.fields`: left = agent field, right = F&O field. Use `data_get_entity_metadata` to confirm names.
- `actions.*.args`: arguments for `api_invoke_action`; placeholders `{invoiceId}`, `{comment}`, `{confirmationToken}`.
- `fx`: rates used to convert to AED when F&O returns other currencies (or extend the mapping to read the F&O exchange rate entity).

### 9.3 Contract for the two CBD workflow action classes

| | Approve | Request change |
|---|---|---|
| Input | Invoice key (`HeaderReference`), comment | Invoice key, comment (corrections list) |
| Behaviour | Completes the **CTSO** workflow work item assigned to the calling user with *Approve* and the comment | Completes the CTSO work item with *Request change* back to Technology Finance |
| Checks | Fails if the invoice is not at the CTSO step or the user is not the assignee | Same |
| Output | New workflow state / next step, or an error message | Same |
| Security | Menu item privilege granted only to the CTSO approver role | Same |

The agent's own single-use confirmation token is enforced in the agent before the call; F&O applies its own workflow and security checks.

### 9.4 Agent settings

`ERP_MODE=mcp`, `ERP_MCP_URL=https://<citadel-gateway>/mcp/d365-erp-mcp`, `ERP_RESOURCE=https://<environment>.operations.dynamics.com`, `ERP_MAPPING_FILE=/app/config/erp-mapping.d365.json`.

### 9.5 Licensing

For agents not built in Copilot Studio, each ERP MCP tool call costs 0.1 Copilot Credits, except for users with Dynamics 365 Finance Premium or Supply Chain Management Premium licences. A review reads 4 entities plus attachments per snapshot (cached for 60 seconds per user); the nightly job reads once per night. Include this in the BOQ update.

### 9.6 Validation in the sandbox

1. With an MCP client (VS Code or MCP Inspector) and a test user, run `tools/list`, then `data_find_entity_type` and `data_get_entity_metadata` for each mapped entity; complete the mapping.
2. Run the agent locally against the sandbox (`ERP_MODE=mcp`, `ERP_MCP_URL` pointing to the sandbox or gateway, `AUTH_MODE=entra` with a client secret for local OBO) and compare the queue and briefs with what the F&O client shows.
3. Execute *Request change* and *Approve* on test invoices and check the workflow history in F&O.

---

## 10. Memo portal MCP server

### 10.1 Design

A new MCP server (`app/memo_mcp_server.py`, streamable HTTP, stateless) exposes the memo portal to the agent and to any other MCP client through Citadel.

| Tool | Purpose |
|---|---|
| `list_memos(months=18)` | Pending memos plus memos created in the last N months, with PO lines, approval history and attachments |
| `list_pending_memos(gate="CTSO")` | Memos waiting at a gate |
| `get_memo(memo_id)` | One memo by ID or reference number |
| `list_vcrs()` | Vendor change request register |
| `get_attachment(doc_ref)` | Attachment as Base64 (content is untrusted data) |
| `memo_workflow_action(memo_id, action, comment, confirmation_token)` | Records the CTSO decision (`approve` or `return`); needs a delegated token and a valid confirmation token |

Authentication: every request needs an Entra token for the *CBD Memo Portal MCP* app: delegated with scope `Memos.ReadWrite` (approver, via OBO from the agent), or app-only with role `Memos.Read.All` (nightly job; read only). The server then calls Microsoft Graph on behalf of the user (or app-only for the nightly job).

Backends: `MEMO_BACKEND=mock` (synthetic data) or `sharepoint` (Graph).

### 10.2 SharePoint mapping

`config/sharepoint-memo-mapping.json` maps the portal lists to the memo record used by the checks. The column names in the file are **assumptions** and must be confirmed with the portal owners (`GET /sites/{site-id}/lists/{list}/columns`).

| Source | Default | Content |
|---|---|---|
| List `Memos` | key column `MemoId` | Memo header (type, vendor selection, contract type, approval route, status, current stage, dates, OPEX year-on-year, etc.) |
| List `Memo PO Lines` | lookup `MemoId` | Vendor, item, type, LPO cost and currency, service period, CAPEX/OPEX AED, payment schedule, VCR ID |
| List `Memo Approval History` | lookup `MemoId` | Gate, action, approver, date, comment |
| Library `Memo Attachments` | column `MemoId` | Document type and title; file downloaded by drive item ID |
| List `VCR Register` | | VCR ID and status |
| Decision columns on `Memos` | `CTSODecision`, `CTSOComment`, `CTSODecisionBy`, `CTSODecisionOn` | Written by `memo_workflow_action` |

Value mappings (for example `In approval` -> `Pending`), list-type fields and date fields are configured in the same file.

**Decision write-back.** The server writes the CTSO decision columns on the memo item; the portal's existing workflow (Power Automate) must react to them and move the memo to the next gate or back to the initiator. Agree with the portal owners whether to (a) add these columns and a trigger to the flow, or (b) replace the write with a call to the flow's own approval mechanism. Both fit the `record_decision` method in `app/sharepoint.py`.

### 10.3 Permissions

| Access | Permission | Grant |
|---|---|---|
| Approver reads and decides (delegated) | Graph `Sites.ReadWrite.All` (delegated) | Admin consent (setup script). Effective access is limited to the user's own permissions on the portal site |
| Nightly job reads (app-only) | Graph `Sites.Selected` (application) + site grant `read` | Admin consent, then grant the site (below) |

Grant read on the memo portal site to the memo app (needs a SharePoint administrator, or an app with `Sites.FullControl.All`):

```http
POST https://graph.microsoft.com/v1.0/sites/{site-id}/permissions
Content-Type: application/json

{ "roles": ["read"],
  "grantedToIdentities": [ { "application": { "id": "<memo-mcp-client-id>", "displayName": "CBD Memo Portal MCP" } } ] }
```

Find the site ID: `GET https://graph.microsoft.com/v1.0/sites/<tenant>.sharepoint.com:/sites/<portal-path>?$select=id` and set `SHAREPOINT_SITE_ID` (format `host,site-collection-guid,web-guid`).

Least-privilege option: replace delegated `Sites.ReadWrite.All` with delegated `Sites.Selected` plus a `write` site grant for the app, if CBD's tenant supports delegated Sites.Selected.

### 10.4 Deployment and settings

Runs as `Deployment/memo-mcp` (2 replicas) behind the **internal** NGINX ingress (`nginx-internal`, private IP) with a TLS certificate from Key Vault. Citadel reaches it over the private network.

Server settings (`deploy/k8s/memo-mcp.env`): `MEMO_BACKEND=sharepoint`, `MEMO_MCP_CLIENT_ID`, `MEMO_MCP_PUBLIC_URL=https://<memo-mcp-host>/mcp`, `MEMO_MCP_ALLOWED_HOSTS=<memo-mcp-host>` (DNS-rebinding protection), `ENTRA_TENANT_ID`, `SHAREPOINT_SITE_ID`, `CONFIRMATION_SECRET` (Key Vault).

Agent settings: `MEMO_MODE=mcp`, `MEMO_MCP_URL=https://<citadel-gateway>/mcp/memo-portal-mcp`, `MEMO_MCP_SCOPE=api://<memo-mcp-client-id>/Memos.ReadWrite`.

### 10.5 Validation

1. Locally with the mock backend: `./scripts/run.ps1 -WithMcp` and `MEMO_MODE=mcp`; the queue matches the demo data (covered by `tests/test_handover.py`).
2. Against the portal site in UAT: `list_pending_memos` returns the memos the user sees in the portal; open a brief and compare fields and attachments.
3. Record a decision on a test memo and confirm the portal workflow routes it.

---

## 11. Foundry IQ knowledge base

### 11.1 What is built

`scripts/build_foundry_iq.py` uses the Azure AI Search REST API **2026-04-01** (GA for search index knowledge sources):

1. Index `cbd-approvals-guides`: one passage per page of the three CBD guides (D1 Memo and LPO Issuance, D2 Invoice Approval, D3 Memo Portal) plus one per check in the catalogue; fields `id`, `content`, `citation`, `guide`, `doc`, `page`; semantic configuration `default`.
2. Knowledge source `cbd-approvals-guides` (kind `searchIndex`) with source data fields `id, content, citation, guide, page`.
3. Knowledge base `cbd-approvals-kb` referencing the knowledge source.
4. A test retrieval.

The agent calls `POST {endpoint}/knowledgebases/cbd-approvals-kb/retrieve?api-version=2026-04-01` with a semantic intent and turns the references into cited passages (for example `D1 p5`).

### 11.2 Steps

```powershell
az login --tenant <cbd-tenant-id>
# The signed-in user needs Search Service Contributor and Search Index Data Contributor on the service.
.venv\Scripts\python.exe scripts/build_foundry_iq.py --endpoint https://<search-service>.search.windows.net
```

Then set `KNOWLEDGE_MODE=foundry-iq` and `FOUNDRY_IQ_ENDPOINT` (the deploy script fills it from the Bicep output). The web identity has *Search Index Data Reader*.

Requirements: semantic ranker enabled on the service (Bicep sets `semanticSearch: 'standard'`); agentic retrieval billing per the service's `knowledgeRetrieval` setting (check the Azure AI Search pricing page for the current free allowance). Local authentication is disabled on the service; use Entra ID.

### 11.3 Maintenance

When a guide changes: replace the PDF in `docs/` (same file-name prefix), rebuild the image, and re-run the script (it uploads with `mergeOrUpload`). Check-catalogue changes in code are picked up the same way. If pages are removed, delete the index first or remove the orphan documents.

---

## 12. Citadel AI hub onboarding

The Citadel Governance Hub uses three contract types: backend contracts (LLMs), **publish contracts** (tools and agents) and **access contracts** (who can use what). This solution adds one publish contract and one access contract. Both parameter files compile against the accelerator modules (`Azure-Samples/ai-hub-gateway-solution-accelerator`).

### 12.1 Publish contract: three MCP tools

File: `deploy/citadel/publish-contract/prod/main.bicepparam`. Copy it to `<citadel-repo>/bicep/infra/citadel-publish-contracts/contracts/cbd-ctso-approvals/prod/` and fill in the placeholders.

| Asset | Type | Gateway endpoint | Backend | Backend auth |
|---|---|---|---|---|
| `workiq-mcp` | `mcp-existing` | `{gateway}/mcp/workiq-mcp` | `https://workiq.svc.cloud.microsoft/mcp` | `none` (user token passes through) |
| `d365-erp-mcp` | `mcp-existing` | `{gateway}/mcp/d365-erp-mcp` | `https://<environment>.operations.dynamics.com/mcp` | `none` (user token passes through) |
| `memo-portal-mcp` | `mcp-existing` | `{gateway}/mcp/memo-portal-mcp` | `https://<memo-mcp-internal-host>/mcp` | `none` (user token passes through) |

Each asset gets an APIM MCP API, a dedicated backend with a circuit breaker, the baseline MCP policy (security handler, usage metrics, alerts) and optional API Center registration (`publishToApiCenter`).

```powershell
az deployment sub create --name publish-cbd-ctso-approvals-prod --location <region> `
  --template-file bicep/infra/citadel-publish-contracts/main.bicep `
  --parameters bicep/infra/citadel-publish-contracts/contracts/cbd-ctso-approvals/prod/main.bicepparam
```

### 12.2 Access contract: one key for the agent

File: `deploy/citadel/access-contract/prod/main.bicepparam`. Copy it to `<citadel-repo>/bicep/infra/citadel-access-contracts/contracts/cbd-ctso-approvals/prod/`.

- One `MULTI` product granting the LLM API (`azure-openai-api`, adjust to the hub's API name) and the three MCP assets.
- The subscription key is written as secret **`citadel-api-key`** into the agent's Key Vault (`keyVaultName` output of the agent infrastructure), together with one endpoint secret per asset. The pods read it through the CSI driver as `CITADEL_API_KEY` (and as the Azure OpenAI key when `AZURE_OPENAI_AUTH=api-key`).
- The identity running the deployment needs *API Management Service Contributor* on the hub and *Key Vault Secrets Officer* on the agent's vault.

### 12.3 Header model and the JWT caveat

Each MCP call from the agent carries:

| Header | Value | Checked by |
|---|---|---|
| `api-key` | Access-contract subscription key | Citadel (product subscription) |
| `Authorization: Bearer ...` | OBO token for the **backend** audience (Work IQ, F&O or memo MCP) | The backend |

The publish contract uses backend `authType: 'none'` so APIM forwards the `Authorization` header unchanged. **Do not enable per-product JWT validation on the `Authorization` header for this product**: the token's audience is the backend, not the gateway, so validation would reject it. If CBD requires a gateway-level identity check, validate a separate header or validate the token with the backend's audience per API.

MCP responses stream (SSE): do not add response-body policies to these APIs.

### 12.4 Network

- AKS spoke VNet peered with the hub; the agent reaches the gateway privately.
- The gateway reaches the memo MCP internal ingress IP (private DNS record for `<memo-mcp-internal-host>`).
- The gateway (or AKS egress, if calling directly) reaches `workiq.svc.cloud.microsoft`, `<environment>.operations.dynamics.com` and `login.microsoftonline.com`.

### 12.5 Validation

```powershell
$h = @{ "api-key" = "<key>"; "Authorization" = "Bearer <user token for the backend>"; "Accept" = "application/json, text/event-stream" }
$body = '{"jsonrpc":"2.0","id":1,"method":"initialize","params":{"protocolVersion":"2025-06-18","capabilities":{},"clientInfo":{"name":"check","version":"1"}}}'
Invoke-WebRequest -Method Post -Uri "https://<gateway>/mcp/memo-portal-mcp" -Headers $h -Body $body -ContentType "application/json"
```

Expect HTTP 200 with the server's capabilities, then usage in the hub's MCP usage metrics (`McpRequests`).

---

## 13. Deployment to AKS

### 13.1 Prerequisites

| Item | Owner |
|---|---|
| Azure subscription and resource group in the agreed region (template default `uaenorth`) | Azure platform |
| Spoke subnet peered to the hub (parameter `aksSubnetId`), or AKS-managed VNet for a first environment | Network |
| Public DNS name for the web app (for example `approvals.cbd.ae`) and TLS certificate in Key Vault | Network / PKI |
| Internal DNS name for the memo MCP server and TLS certificate in Key Vault | Network / PKI |
| Entra admin group for AKS cluster administration (`aksAdminGroupIds`) | Identity |
| Workstation: Azure CLI, `kubectl` and `kubelogin` (`az aks install-cli`), PowerShell 7, Python 3.12 | Deployer |
| Azure Policy compatibility (private endpoints, disabled public access) reviewed | Security |

### 13.2 Infrastructure (Bicep)

`deploy/infra/main.bicep` (resource group scope) creates:

| Resource | Configuration |
|---|---|
| Log Analytics | 90-day retention; Container insights |
| Azure Container Registry | Standard, admin user disabled; AKS kubelet identity has AcrPull |
| AKS | Standard tier, Azure Linux nodes in 3 zones (system pool with critical-addons taint + apps pool), Entra integration with Azure RBAC, local accounts disabled, OIDC issuer and workload identity, Azure CNI overlay with Cilium (network policy), application routing (managed NGINX), Key Vault Secrets Store CSI driver with rotation, image cleaner, patch auto-upgrade; optional private API server |
| User-assigned identities | Web and memo MCP, with federated credentials for the service accounts |
| Key Vault | RBAC, soft delete and purge protection |
| Azure AI Search | Basic, semantic ranker, local auth disabled (optional: `deploySearch=false`) |
| Role assignments | Key Vault Secrets User, Search Index Data Reader, optional Cognitive Services OpenAI User on the CBD account |

Adjust `deploy/infra/main.bicepparam` (prefix, environment, region, subnet, private cluster, admin groups, Azure OpenAI resource ID). For locked-down landing zones, switch Key Vault and Search to private endpoints per CBD policy.

### 13.3 Deployment sequence

| Step | Command | Result |
|---|---|---|
| 1 | Copy `deploy/settings.example.json` to `deploy/settings.prod.json` and fill in | Settings (no secrets) |
| 2 | `./scripts/deploy-aks.ps1 -Settings deploy/settings.prod.json -InfraOnly` | Infrastructure; prints the AKS OIDC issuer |
| 3 | `./scripts/setup-entra.ps1 -PublicHost <host> -AksOidcIssuer <issuer> -ErpEnvironmentUrl <f&o url> -EnableWorkIQ` | App registrations, roles, groups, federation, consent; `deploy/entra.outputs.json` |
| 4 | Import TLS certificates into Key Vault; set `tlsCertKeyVaultUri` and `memoTlsCertKeyVaultUri` | |
| 5 | Citadel publish and access contracts (section 12) | Tools published; `citadel-api-key` in the agent vault |
| 6 | Complete `config/erp-mapping.d365.json` and `config/sharepoint-memo-mapping.json` (sections 9, 10) | |
| 7 | `./scripts/deploy-aks.ps1 -Settings deploy/settings.prod.json -SkipInfra` | Image built in ACR, Key Vault secrets, manifests applied, rollout, health check |
| 8 | DNS: public host -> public ingress IP; memo MCP host -> internal ingress IP (printed by the script) | |
| 9 | `python scripts/build_foundry_iq.py --endpoint <search endpoint>` | Knowledge base |
| 10 | `./scripts/package-teams-app.ps1 -PublicBaseUrl https://<host> -EntraClientId <id>` and upload (section 14) | Teams app |
| 11 | Acceptance tests (section 16) | |

`deploy-aks.ps1` details: builds `cbd-approvals:<timestamp>` with `az acr build`; ensures the Key Vault secrets `confirmation-secret` (random, kept across runs), `citadel-api-key`, `azure-openai-api-key`, `azure-realtime-api-key` exist (`not-used` when a feature is off; keys from environment variables, never from files); attaches the vault to application routing; renders `deploy/k8s` with kustomize and substitutes the `${...}` values; fails on any unresolved placeholder; applies, restarts and waits for the rollouts; checks `https://<host>/healthz`.

Code-only updates: `deploy-aks.ps1 -SkipInfra`. Re-apply manifests without a new image: `-SkipInfra -SkipBuild`.

### 13.4 Configuration in the cluster

| Object | Source |
|---|---|
| `ConfigMap/approvals-web-config` | `deploy/k8s/web.env` + settings |
| `ConfigMap/memo-mcp-config` | `deploy/k8s/memo-mcp.env` + settings |
| `Secret/approvals-web-secrets`, `Secret/memo-mcp-secrets` | Synced from Key Vault by the CSI driver while a pod mounts the volume |

Changing a setting: edit the settings file and re-run with `-SkipInfra -SkipBuild`. Changing a secret: update it in Key Vault; the CSI driver syncs within about 2 minutes; restart the deployment so the environment variables are reloaded.

### 13.5 Scaling constraints

- `approvals-web` runs **one replica** (`Recreate` strategy). Sessions, open sign-off cards, conversation history and the prepared voice secrets are in memory, and the audit trail is a file. To scale out, move sessions and cards to Azure Cache for Redis and the audit trail to a database (Cosmos DB or Azure SQL), then enable session affinity or make the app stateless.
- `memo-mcp` is stateless and can scale horizontally.
- Load is low (about 255 items a month, a handful of concurrent users); one replica on `Standard_D4ds_v5` nodes is ample.

---

## 14. Microsoft Teams app (no bot)

### 14.1 What it is

A Teams app with one **personal tab** ("Approvals") that loads `https://<host>/teams?host=teams`. Inside Teams the preview chrome is hidden and the tab shows the conversation with the agent (text and voice), the approvals dashboard and the About page. There is no bot, no messaging extension and no proactive messaging; the digest is shown when the tab opens.

Manifest (`teams/manifest.template.json`, schema 1.19): `staticTabs` (personal), `webApplicationInfo` (`id` = CBD CTSO Approvals client ID, `resource` = `api://<host>/<client-id>`), `validDomains` = host, `devicePermissions: ["media"]` for the microphone, `permissions: ["identity"]`.

### 14.2 SSO

TeamsJS (`web/vendor/MicrosoftTeams.min.js`, version 2.47.0, served from the app so the content security policy stays `'self'`) calls `authentication.getAuthToken()`. This works silently because the Teams and Microsoft 365 client IDs are pre-authorised on the `access_as_user` scope (section 6.1). If the user is not in any approvals group, the tab shows "You are not assigned to the CTSO Approvals app".

### 14.3 Build and publish

```powershell
./scripts/package-teams-app.ps1 -PublicBaseUrl https://approvals.cbd.ae -EntraClientId <client-id> -Version 1.0.0
# -> dist/cbd-ctso-approvals-teams.zip (the Teams app ID is kept in teams/.teams-app-id so updates replace the same app)
```

Teams admin center:

1. **Teams apps** > **Manage apps** > **Upload new app** > upload the zip.
2. Set the app to **available** only to the approvals groups. Depending on the tenant's admin center version, use the app's **Users and groups** availability setting or an **app permission policy**.
3. Optional: an **app setup policy** to pin "CTSO Approvals" for the approvers group.
4. For updates, increase `-Version` and upload the new package to the same app.

### 14.4 Considerations

- The web host must be reachable over HTTPS from users' devices (Teams desktop and web load the tab directly).
- Third-party cookie restrictions: the session cookie is `Partitioned`; the app also re-authenticates silently with TeamsJS when the session expires.
- Microphone: users accept the Teams device permission prompt the first time they use voice.
- The same tab works in the Microsoft 365 app and Outlook (hosts already allowed in `frame-ancestors`).

---

## 15. Operations

### 15.1 Monitoring

| Signal | Where |
|---|---|
| Liveness/readiness | `/healthz`; Kubernetes probes |
| Container logs, restarts, resources | Container insights (Log Analytics) |
| Agent turns, tool calls, recommendations, sign-offs, decisions, sign-ins, connector errors, nightly runs | Audit trail (`/app/data/runtime/audit.jsonl`, **Audit log** panel for approvers and admins) |
| Model and tool usage, throttling | Citadel dashboards (LLM and MCP usage) |
| Work IQ and ERP MCP consumption | Microsoft 365 admin center > Copilot > Cost Management |

Suggested alerts: pod restarts of `approvals-web`; failed `nightly-review` jobs (`kube_job_status_failed`); `connector_error` and `chat_error` events in the audit trail; Citadel 429s on the product; certificate expiry in Key Vault.

### 15.2 Routine tasks

| Task | How |
|---|---|
| Rule changes | Rules tab (Admins group). Versioned; before/after values in the audit trail; *Restore defaults* available |
| Rotate the Citadel key | Access contract key rotation (`usePrimaryKey`/`keyRotationEnabled`) writes the new key to Key Vault; restart `approvals-web` |
| Rotate the confirmation signing key | New value in `confirmation-secret`; restart both deployments (open sign-off cards are invalidated) |
| Renew TLS certificates | Update the Key Vault certificate; application routing picks it up |
| Update guides | Section 11.3 |
| Upgrade the app | `deploy-aks.ps1 -SkipInfra` |
| Kubernetes upgrades | Patch auto-upgrade is on; plan minor upgrades in a maintenance window |
| Dependency updates | Update `requirements.txt`, refresh `requirements.lock` from a tested environment, run the tests |

### 15.3 Backup and recovery

- **Rules, audit trail and nightly results**: Azure Files share (`Retain` reclaim policy). Enable Azure Backup for Azure Files on the storage account, or copy the share daily.
- **Business data** is not stored by the solution; F&O and SharePoint remain the systems of record.
- **Recovery**: redeploy infrastructure and app with the scripts; restore the file share; re-run `setup-entra.ps1` only if app registrations were lost.

---

## 16. Testing and acceptance

### 16.1 Automated tests

`.venv\Scripts\python.exe -m pytest -q` runs 57 tests:

- Check engine and rule administration (`tests/test_checks.py`, `tests/test_rules.py`).
- Production paths (`tests/test_handover.py`): the snapshot read through the ERP and memo portal MCP servers produces the **same check results** as the systems of record; decisions are executed through the MCP write tools; a forged confirmation token is rejected by the memo MCP server; Entra token validation (tenant, audience, scope, roles, groups); API role enforcement and card ownership; Teams SSO session cookie; Azure OpenAI auth modes; Foundry IQ and Work IQ response mapping; nightly job storage; memo MCP token verifier.

### 16.2 Acceptance test plan (UAT)

| # | Scenario | Expected |
|---|---|---|
| A1 | Approver opens the Teams tab | Signed in silently; name and digest shown; no sign-in prompt |
| A2 | User not in any group opens the tab | "Not assigned" message; no data |
| A3 | Member of Users group opens a brief and tries to approve | Brief shown; approval refused (403) |
| A4 | Queue matches F&O and the memo portal | Same items, amounts and stages as the source systems |
| A5 | Brief for a clean invoice | READY TO APPROVE with evidence and citations |
| A6 | Brief for an invoice exceeding the PO balance | REQUEST CHANGE with the blocking finding |
| A7 | Policy question | Answer cites guide and page (Foundry IQ) |
| A8 | Work IQ context | Related emails/meetings shown with source "Work IQ" |
| A9 | Approve an invoice | Sign-off card; after confirm, F&O workflow history shows the CTSO approval by the CTSO user |
| A10 | Request change on an invoice | F&O work item returned to Technology Finance; never rejected |
| A11 | Approve / return a memo | Decision columns written; portal workflow routes the memo |
| A12 | Batch approve ready items | One card listing every item; nothing executes before confirmation |
| A13 | Voice (if enabled) | Push-to-talk briefing; sign-off by "confirm" |
| A14 | Rules admin changes a severity | Change visible in the queue; recorded in the audit trail |
| A15 | Nightly job | `kubectl create job --from=cronjob/nightly-review test-run`; findings and summary on the dashboard |
| A16 | Citadel | Requests visible in the hub metrics for the LLM API and the three MCP tools |
| A17 | Security headers | `frame-ancestors` allows only Teams/Microsoft 365 hosts; HSTS present |

---

## 17. Known limitations, risks and open items

| # | Item | Impact | Mitigation / next step |
|---|---|---|---|
| L1 | F&O entity names, CBD extension fields, workflow work item entity and the two workflow action classes are not yet built or confirmed | Live invoice path cannot run until done | F&O team builds per section 9.3; complete the mapping in the sandbox |
| L2 | SharePoint column names and the decision write-back are assumptions | Memo path cannot run until confirmed | Workshop with portal owners (section 10.2) |
| L3 | Document checks (amounts, periods, signatures, page numbers) use text extraction tuned on synthetic PDFs | Possible false findings on real documents | Validate on a sample of real memos and invoices; consider Azure AI Content Understanding / Document Intelligence |
| L4 | Web app is single-replica with in-memory sessions | No horizontal scale; restart signs users out (silent re-auth in Teams) | Redis and a database before scale-out (section 13.5) |
| L5 | Audit trail is a file on Azure Files | Not tamper-evident | Ship events to Log Analytics or an append-only store if required by audit |
| L6 | Voice uses `gpt-realtime` outside UAE (not available in UAE North) and does not go through Citadel | Data residency and governance | CBD decision: accept, or disable voice |
| L7 | Work IQ `retrieve` is in public preview | Behaviour and schema may change | The client reads the advertised payload; re-test on schema updates |
| L8 | Citadel JWT validation must stay off for the tool product (section 12.3) | Security review point | Document as an accepted design, or validate a separate header |
| L9 | Copilot Credits consumption (Work IQ API, ERP MCP tool calls) | Running cost | Spending policy limits; include in the BOQ |
| L10 | BOQ still prices Bot Service, Container Apps and the Batch API | Commercial figures out of date | Update the BOQ for AKS, Citadel, Work IQ and ERP MCP credits |
| L11 | Automated tests use stand-in MCP servers; the scripts and IaC have not yet been run in the CBD tenant | Environment-specific issues may appear | Deployment and integration in a CBD non-production environment first |
| L12 | Teams app availability is controlled in the Teams admin center, separately from Entra assignment | Users outside the groups might see the app but cannot use it | Restrict availability to the groups (section 14.3) |

---

## 18. Action plan and owners

| # | Action | Owner | Depends on |
|---|---|---|---|
| 1 | Confirm region, subscription, network design (spoke, peering, DNS) and naming | CBD Azure platform | |
| 2 | Deploy infrastructure (`-InfraOnly`) in non-production | CBD Azure platform (Microsoft support) | 1 |
| 3 | Run `setup-entra.ps1`; create or nominate the three security groups; admin consent | CBD Entra / M365 admin | 2 |
| 4 | Work IQ: enable tenant, Copilot Credits billing, spending policy, MCP policy (section 8) | CBD M365 admin, Billing admin | 3 |
| 5 | F&O: enable ERP MCP, Allowed MCP clients, service user; build CBD entity extensions and the two workflow action classes; complete the mapping | CBD F&O team / partner | 3 |
| 6 | Memo portal: confirm columns, add decision columns and flow trigger, grant the memo app on the site | CBD memo portal owners, SharePoint admin | 3 |
| 7 | Citadel: deploy publish and access contracts; confirm LLM API name; network path to the memo MCP ingress | CBD AI platform (Citadel) | 2, 3 |
| 8 | TLS certificates and DNS records | CBD network / PKI | 2 |
| 9 | Deploy the application (`-SkipInfra`) and build Foundry IQ | CBD Azure platform | 4-8 |
| 10 | Package and publish the Teams app; restrict availability | CBD Teams admin | 9 |
| 11 | UAT (section 16.2) with the CTSO office | CBD Technology | 9, 10 |
| 12 | Security review: identity model, Citadel header model, data residency for voice, audit retention | CBD Security | 9 |
| 13 | Update the BOQ for the production design | Microsoft | |
| 14 | Production deployment and hypercare | CBD with Microsoft | 11, 12 |

---

## Appendix A: configuration reference

Web app and nightly job (`deploy/k8s/web.env`, `.env.example`). Secrets marked (KV) come from Key Vault.

| Variable | Default | Description |
|---|---|---|
| `AZURE_OPENAI_ENDPOINT` | | Azure OpenAI account or Citadel gateway URL |
| `AZURE_OPENAI_DEPLOYMENT` | `gpt-5-mini` | Chat model deployment (or gateway model name) |
| `AZURE_OPENAI_API_VERSION` | `2025-04-01-preview` | API version |
| `AZURE_OPENAI_AUTH` | `api-key` if a key is set, else `entra` | `entra` or `api-key` |
| `AZURE_OPENAI_API_KEY` (KV) | | Key for `api-key` mode |
| `AZURE_OPENAI_TOKEN_SCOPE` | `https://cognitiveservices.azure.com/.default` | Entra scope for `entra` mode |
| `AGENT_REASONING_EFFORT` | `low` | Reasoning effort for the agent and the nightly summary |
| `AZURE_REALTIME_ENDPOINT` | | Voice; empty disables voice |
| `AZURE_REALTIME_DEPLOYMENT` / `_VOICE` / `_TRANSCRIBE_MODEL` | `gpt-realtime-1.5` / `marin` / `whisper-1` | Voice model settings |
| `AZURE_REALTIME_AUTH`, `AZURE_REALTIME_API_KEY` (KV) | `entra` | Voice auth |
| `NIGHTLY_LLM_SUMMARY`, `NIGHTLY_DEPLOYMENT` | `true`, agent deployment | Nightly summary |
| `AUTH_MODE` | `accesskey` | `entra` in production |
| `ENTRA_TENANT_ID`, `ENTRA_CLIENT_ID`, `ENTRA_APP_ID_URI` | | Agent app registration |
| `ENTRA_CLIENT_SECRET` | | Local development only; AKS uses workload identity federation |
| `ENTRA_GROUP_USERS` / `_APPROVERS` / `_ADMINS` | | Optional group object IDs (alternative to app roles) |
| `PUBLIC_BASE_URL` | | `https://<host>`; browser sign-in redirect |
| `FRAME_ANCESTORS` | `'self'` (+ Teams hosts in `entra` mode) | Override the framing policy |
| `CONFIRMATION_SECRET` (KV) | random per process | Signing key for sign-off tokens; shared with the memo MCP server |
| `CONFIRMATION_TTL_SECONDS` | `600` | Sign-off token lifetime |
| `CITADEL_API_KEY` (KV), `CITADEL_API_KEY_HEADER` | `api-key` | Access-contract key for MCP calls |
| `ERP_MODE`, `ERP_MCP_URL`, `ERP_RESOURCE`, `ERP_MAPPING_FILE` | `mock` | Dynamics 365 ERP MCP |
| `MEMO_MODE`, `MEMO_MCP_URL`, `MEMO_MCP_SCOPE` | `mock` | Memo portal MCP |
| `WORKIQ_MODE`, `WORKIQ_MCP_URL`, `WORKIQ_SCOPE` | `simulated` | Work IQ MCP |
| `KNOWLEDGE_MODE`, `FOUNDRY_IQ_ENDPOINT`, `FOUNDRY_IQ_KNOWLEDGE_BASE`, `FOUNDRY_IQ_KNOWLEDGE_SOURCE`, `FOUNDRY_IQ_INDEX`, `FOUNDRY_IQ_API_VERSION`, `FOUNDRY_IQ_API_KEY` | `local`, `cbd-approvals-kb`, `cbd-approvals-guides`, `cbd-approvals-guides`, `2026-04-01` | Foundry IQ |
| `DEMO_ACCESS_KEY`, `DEMO_ADMIN_KEY`, `DEMO_APPROVER_NAME`, `DEMO_APPROVER_UPN` | | Demo mode only |
| `APP_HOST`, `APP_PORT` | `127.0.0.1`, `8070` (container: `0.0.0.0`, `8000`) | Listener |

Memo portal MCP server (`deploy/k8s/memo-mcp.env`):

| Variable | Description |
|---|---|
| `MEMO_BACKEND` | `mock` or `sharepoint` |
| `MEMO_MCP_PORT` | Default `8766` |
| `MEMO_MCP_CLIENT_ID` | Memo MCP app registration; when set, every request needs a valid token |
| `MEMO_MCP_CLIENT_SECRET` | Local development only |
| `MEMO_MCP_PUBLIC_URL` | Resource URL advertised in OAuth metadata |
| `MEMO_MCP_ALLOWED_HOSTS` | Host header allow list (DNS-rebinding protection) |
| `ENTRA_TENANT_ID` | Tenant |
| `SHAREPOINT_SITE_ID`, `SHAREPOINT_MAPPING_FILE` | Portal site and mapping |
| `CONFIRMATION_SECRET` (KV) | Same value as the web app |

---

## Appendix B: interfaces and tool contracts

### B.1 Web API (selected)

| Method and path | Role | Purpose |
|---|---|---|
| `GET /healthz` | public | Liveness |
| `POST /api/auth/teams` | public (Bearer SSO token) | Teams SSO session |
| `GET /auth/login`, `GET /auth/callback` | public | Browser sign-in (authorization code with PKCE) |
| `GET /api/health` | User | Signed-in user, roles, connector modes |
| `GET /api/inbox`, `GET /api/digest`, `GET /api/nightly` | User | Queue, digest, overnight review |
| `GET /api/items/{system}/{id}` | User | Brief: detail, checks, draft note, Work IQ context |
| `GET /api/policy/search` | User | Policy passages |
| `POST /api/chat` | User | Agent turn |
| `POST /api/realtime/session`, `/tool`, `/prepare`, `GET /status` | User | Voice |
| `POST /api/confirmations` | Approver | Create a sign-off card |
| `POST /api/confirmations/{id}/confirm` / `cancel` | Approver (card owner) | Execute or cancel |
| `GET /api/audit` | Approver or Admin | Audit events |
| `GET /api/admin/rules` | User | Rule set (read) |
| `PUT/POST/DELETE /api/admin/...` | Admin | Rule administration |

### B.2 MCP tools used by the agent

| Server | Tools called |
|---|---|
| Work IQ MCP | `retrieve` |
| Dynamics 365 ERP MCP | `data_find_entities` (per mapping), attachment tool (per mapping), `api_invoke_action` (two CBD actions) |
| Memo portal MCP | `list_memos`, `list_vcrs`, `get_attachment`, `memo_workflow_action` |

### B.3 Token audiences

| Call | Token |
|---|---|
| Teams tab -> web app | SSO token, audience `api://<host>/<client-id>`, scope `access_as_user` |
| Web app -> Work IQ | OBO, `api://workiq.svc.cloud.microsoft/WorkIQAgent.Ask` |
| Web app -> F&O | OBO, `https://<environment>.operations.dynamics.com/.default` (nightly: client credentials) |
| Web app -> memo MCP | OBO, `api://<memo-client-id>/Memos.ReadWrite` (nightly: client credentials, role `Memos.Read.All`) |
| Memo MCP -> Graph | OBO `https://graph.microsoft.com/.default` (nightly: app-only `Sites.Selected`) |
| Web app -> Azure OpenAI / AI Search | Workload identity (managed identity), or Citadel key |

---

## Appendix C: command reference

```powershell
# Local demo and tests
./scripts/run.ps1                     # http://127.0.0.1:8070
./scripts/run.ps1 -WithMcp            # + F&O mock MCP (8765) and memo portal MCP (8766)
.venv\Scripts\python.exe -m pytest -q

# Entra ID
./scripts/setup-entra.ps1 -PublicHost <host> -AksOidcIssuer <issuer> -ErpEnvironmentUrl https://<env>.operations.dynamics.com -EnableWorkIQ

# Azure and AKS
./scripts/deploy-aks.ps1 -Settings deploy/settings.prod.json -InfraOnly
./scripts/deploy-aks.ps1 -Settings deploy/settings.prod.json -SkipInfra
./scripts/deploy-aks.ps1 -Settings deploy/settings.prod.json -SkipInfra -SkipBuild

# Foundry IQ
.venv\Scripts\python.exe scripts/build_foundry_iq.py --endpoint https://<search>.search.windows.net

# Teams package
./scripts/package-teams-app.ps1 -PublicBaseUrl https://<host> -EntraClientId <client-id> -Version 1.0.1

# Cluster operations
kubectl -n cbd-approvals get pods,cronjobs,ingress
kubectl -n cbd-approvals logs deploy/approvals-web --tail 200
kubectl -n cbd-approvals create job --from=cronjob/nightly-review nightly-manual-1
kubectl -n cbd-approvals rollout restart deployment/approvals-web
```
