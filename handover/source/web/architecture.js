"use strict";
// Architecture tab: component diagram + synchronized sequence flow, drawn as SVG from one model.

const ARCH = (() => {
  const IC = (n) => `/static/icons/${n}.svg`;
  const STATUS = {
    live: { label: "Live in demo", cls: "live" },
    standin: { label: "Local stand-in", cls: "standin" },
    simulated: { label: "Simulated data", cls: "sim" },
    target: { label: "Target (production)", cls: "target" },
    proposed: { label: "Proposed", cls: "proposed" },
    sor: { label: "System of record", cls: "sor" },
    user: { label: "User", cls: "user" },
  };

  const COLS = [
    { id: "channels", x: 40, w: 210, title: "Channels" },
    { id: "edge", x: 300, w: 230, title: "Edge, identity & safety" },
    { id: "agent", x: 580, w: 250, title: "Agent runtime \u00b7 AKS" },
    { id: "tools", x: 880, w: 250, title: "Tools & knowledge (MCP)" },
    { id: "systems", x: 1180, w: 250, title: "Systems of record" },
  ];
  const col = (id) => COLS.find((c) => c.id === id);

  const N = (id, c, y, icon, title, sub, status, prod, demo, h = 64) => ({ id, x: col(c).x, w: col(c).w, y, h, icon, title, sub, status, prod, demo });
  const nodes = [
    N("ctso", "channels", 100, "m365-person", "CTSO", "Executive approver", "user",
      "Reviews and signs decisions from Teams or the cockpit, by voice or touch.", "Signed in with the Azure CLI identity of the presenter."),
    N("teams", "channels", 200, "m365-teams-chat", "Microsoft Teams", "Personal tab \u00b7 push-to-talk", "standin",
      "Primary channel: a Teams personal tab with the digest, briefs, sign-off cards and hands-free voice with gpt-realtime.", "Teams look-alike web page (/teams); deployed, the same page loads inside Teams with ?host=teams."),
    N("cockpit", "channels", 300, "m365-laptop", "Approvals Cockpit", "Executive web desk", "live",
      "Desktop view of the queue, decision briefs, batch sign-off and audit trail.", "This web app (FastAPI + static UI)."),
    N("bot", "edge", 100, "entra-id", "Teams tab SSO", "No bot \u00b7 security groups", "target",
      "Teams app with a personal tab (no Azure Bot Service). Teams SSO gives the app the user's token; app roles assigned to security groups decide who can view, approve or administer rules.", "Access key sign-in for the demo; AUTH_MODE=entra switches to Entra ID."),
    N("gateway", "edge", 200, "ai-gateway", "Citadel AI Gateway (APIM)", "LLM + MCP tools \u00b7 quotas, logs", "target",
      "Single governed entry for model and tool calls: access-contract key, token quotas, usage metrics and logging for Azure OpenAI and the three MCP tools.", "Configurable: point AZURE_OPENAI_ENDPOINT and the MCP URLs at the gateway."),
    N("safety", "edge", 380, "content-safety", "Azure AI Content Safety", "Prompt Shields", "target",
      "Detects prompt-injection in attachments and user input at the gateway.", "Local detector flags hidden instructions in PDFs (see the Litware SOW)."),
    N("entra", "edge", 470, "entra-id", "Microsoft Entra ID", "User OBO \u00b7 workload identity", "live",
      "Actions run in the approver's identity (on-behalf-of); pods use AKS workload identity; no secrets in code or images.", "Azure CLI token for Azure OpenAI and the realtime session; ephemeral WebRTC secret minted server-side."),
    N("agent", "agent", 130, "aks", "Approvals agent on AKS", "Orchestrator \u00b7 tools \u00b7 sign-off gate", "live",
      "Container on Azure Kubernetes Service: agent instructions, tool calling, check engine and the human sign-off gate; workload identity, Key Vault secrets, private connectors.", "The same Python orchestrator and container image.", 80),
    N("llm", "agent", 250, "azure-openai", "Azure OpenAI", "Customer deployment \u00b7 configurable", "live",
      "Plans tool calls, writes executive briefs and drafts decision notes. Endpoint, deployment, API version and auth are environment settings.", "Live deployment set in AZURE_OPENAI_*."),
    N("voice", "agent", 350, "foundry-models", "gpt-realtime-1.5", "Speech-to-speech \u00b7 WebRTC", "live",
      "Low-latency voice conversation in Teams with display tools that put cards on screen.", "Live deployment set in AZURE_REALTIME_*, push-to-talk with noise gating."),
    N("batch", "agent", 470, "aks", "Nightly review job", "02:00 AKS CronJob \u00b7 Azure OpenAI", "live",
      "Read-only overnight review of the whole pipeline: re-runs the checks on every open item, finds PO over-commitment, contracts ending without renewal, wrong-PO billing and SLA risk, and summarises them through the bank's Azure OpenAI endpoint. Results feed the dashboard.",
      "The Overnight review panel runs the same detectors on demand when no scheduled run exists for today."),
    N("erpmcp", "tools", 90, "d365-finance-operations", "Dynamics 365 ERP MCP server", "Data, form & action tools", "standin",
      "Microsoft's ERP MCP server, published through Citadel: data tools read invoices, POs and workflow; action tools run Approve / Request change as the user.", "Mock MCP server with the same tool names (data_find_entities, api_invoke_action); ERP_MODE=mcp switches to the live server."),
    N("memomcp", "tools", 180, "m365-documents", "Memo portal MCP", "Built for this solution \u00b7 on AKS", "standin",
      "MCP server on AKS over the SharePoint memo list and library (Microsoft Graph, user's permissions), published through Citadel; records the CTSO decision.", "Same MCP server with the mock backend over synthetic memos."),
    N("workiq", "tools", 270, "m365-lightbulb", "Work IQ MCP", "Mail, meetings, chats, files", "simulated",
      "Work IQ MCP retrieve, through Citadel, with the approver's own Microsoft 365 permissions (e.g. the vendor's email withdrawing a duplicate invoice).", "Synthetic signals per item; WORKIQ_MODE=mcp switches to Work IQ."),
    N("checks", "tools", 360, "container-apps", "Check engine", "31 rules \u00b7 admin-configurable", "live",
      "Deterministic DoA, attachment, PO, duplicate, VAT and SLA checks with guide citations; rules and thresholds editable by rules administrators.", "Same Python rules in the agent container (unit tested)."),
    N("docs", "tools", 450, "document-intelligence", "Content Understanding", "SOW, quotation & invoice PDFs", "standin",
      "Extracts amounts, periods, signatures, page numbering and legal clauses from attachments.", "pypdf + field extraction on generated synthetic PDFs."),
    N("kb", "tools", 540, "foundry-iq", "Foundry IQ", "Approval guides D1\u2013D3", "standin",
      "Knowledge base on Azure AI Search (agentic retrieval) built from the bank's memo, LPO and invoice guides and the check catalogue; answers cite guide pages.", "Local BM25 index over the same passages; KNOWLEDGE_MODE=foundry-iq switches to the knowledge base."),
    N("d365", "systems", 90, "dynamics-365", "Dynamics 365 Finance & Operations", "Vendor invoices \u00b7 POs \u00b7 workflow", "sor",
      "System of record for vendor invoices, purchase orders and the DoA workflow.", "Synthetic F&O entities in the demo data store."),
    N("sp", "systems", 180, "m365-documents", "Memo portal (SharePoint)", "Memos \u00b7 LPOs \u00b7 attachments", "sor",
      "System of record for memos and LPO approvals.", "Synthetic memos and attachments."),
    N("m365", "systems", 270, "m365-mail", "Microsoft 365", "Outlook \u00b7 Teams \u00b7 SharePoint", "sor",
      "The approver's mail, meetings, chats and files, read via Work IQ with their own permissions.", "Simulated."),
  ];
  const GOV_Y = 660;
  const gov = [
    ["logicapps", 300, "container-registry", "Container Registry", "Signed images \u00b7 AcrPull", "target", "Stores the agent image; AKS pulls it with its kubelet identity.", "Image built from the same Dockerfile."],
    ["cosmos", 560, "storage", "Audit trail", "Decisions \u00b7 rules \u00b7 nightly runs", "standin", "Record of every assessment, sign-off and outcome with trace IDs, on a persistent volume (Azure Files, private endpoint).", "Append-only JSONL audit log (Audit trail panel)."],
    ["appins", 820, "monitor", "Azure Monitor", "Container insights \u00b7 logs", "target", "Cluster and container logs and metrics; gateway usage metrics in Citadel.", "Trace IDs and latency are logged in the audit trail."],
    ["keyvault", 1080, "key-vault", "Key Vault", "Secrets \u00b7 TLS certificates", "target", "Holds the sign-off signing key, the Citadel access-contract key and the TLS certificates; mounted with the Secrets Store CSI driver.", "Signing secret in the local .env file."],
  ].map(([id, x, icon, title, sub, status, prod, demo]) => ({ id, x, w: 220, y: GOV_Y + 30, h: 64, icon, title, sub, status, prod, demo }));
  nodes.push(...gov);
  const byId = Object.fromEntries(nodes.map((n) => [n.id, n]));

  const edges = [
    ["ctso", "teams", "", "v"], ["ctso", "cockpit", "", "lv"], ["teams", "bot", ""], ["bot", "gateway", "", "v"],
    ["cockpit", "gateway", "HTTPS"],
    ["gateway", "agent", ""], ["agent", "llm", "", "v"], ["llm", "voice", "", "v"],
    ["teams", "voice", "WebRTC audio", "path", "M250,240 H272 V312 H562 V382 H576", [420, 306]],
    ["agent", "erpmcp", "MCP"], ["erpmcp", "d365", ""],
    ["agent", "memomcp", "MCP"], ["memomcp", "sp", ""],
    ["agent", "workiq", ""], ["workiq", "m365", ""],
    ["agent", "checks", ""], ["checks", "docs", "", "v"], ["agent", "kb", ""],
    ["batch", "checks", ""], ["batch", "cosmos", "findings", "v"],
  ].map(([a, b, label, kind, d, lp], i) => ({ id: `e${i}`, a, b, label, kind: kind || "h", d, lp }));

  // Scenario: voice review of the Adatum invoice with Work IQ context, request change, human sign-off.
  const LANES = [
    ["ctso", "CTSO", "m365-person"], ["teams", "Teams", "m365-teams-chat"], ["gateway", "AI Gateway", "ai-gateway"],
    ["agent", "Approvals agent", "aks"], ["erpmcp", "D365 via ERP MCP", "d365-finance-operations"],
    ["memomcp", "Memo portal", "m365-documents"], ["workiq", "Work IQ", "m365-lightbulb"], ["checks", "Checks & docs", "container-apps"],
    ["audit", "Audit", "cosmos-db"],
  ];
  const S = (from, to, label, detail, active, ret = false) => ({ from, to, label, detail, active, ret });
  const STEPS = [
    S("agent", "teams", "Morning digest", "The CTSO opens the Approvals tab in Teams; the agent shows the digest: 13 items, 2 overdue, 5 need attention, plus the overnight review findings.", ["batch", "agent", "bot", "teams"]),
    S("ctso", "teams", "\u201cReview the Adatum service desk invoice\u201d", "The CTSO holds Space and speaks. Push-to-talk and a local speech gate keep room noise out; gpt-realtime-1.5 handles the conversation.", ["ctso", "teams", "voice"]),
    S("teams", "agent", "Signed-in request", "Teams SSO token for the agent app; the agent calls models and tools through the Citadel gateway, tools on behalf of the user.", ["teams", "bot", "gateway", "entra", "safety", "agent"]),
    S("agent", "erpmcp", "Invoice, PO balance, history, workflow", "ERP MCP data tools read the invoice header and lines, PO approved/used/unused amounts, every previous invoice on the PO and the workflow steps.", ["agent", "erpmcp", "d365"]),
    S("erpmcp", "agent", "AED 63,000 vs PO balance AED 42,000", "Prior invoice ADT-INV-2609 for the same period is already paid.", ["agent", "erpmcp", "d365"], true),
    S("agent", "memomcp", "Originating memo & attachments", "Invoice \u2192 PO \u2192 memo linkage confirms vendor, scope and payment schedule.", ["agent", "memomcp", "sp"]),
    S("agent", "workiq", "Related Microsoft 365 context", "Work IQ finds Adatum's email \u201cPlease disregard ADT-INV-2609-R1\u201d and a Teams chat from Technology Finance.", ["agent", "workiq", "m365"]),
    S("agent", "checks", "31 policy checks + document analysis", "Blocking: exceeds PO balance by AED 21K and duplicates the paid September invoice. Citations: Invoice guide p8 and p12.", ["agent", "checks", "docs", "kb"]),
    S("agent", "teams", "Brief card + one-sentence answer", "\u201cThis invoice should be returned: it exceeds the PO balance and duplicates a paid invoice; Adatum has asked to withdraw it.\u201d", ["agent", "llm", "voice", "teams"], true),
    S("ctso", "teams", "\u201cRequest the change\u201d \u2192 sign-off card", "The agent can only prepare a card. The drafted note lists the corrections.", ["ctso", "teams", "agent"]),
    S("ctso", "teams", "\u201cConfirm\u201d: human sign-off", "The app, not the model, mints a single-use token bound to this item, action and comment.", ["ctso", "teams", "entra"]),
    S("teams", "erpmcp", "Request change as the user (OBO)", "ERP MCP action tool runs the D365 workflow action in the approver's identity. Invoices are never rejected.", ["teams", "gateway", "erpmcp", "d365", "entra"]),
    S("erpmcp", "teams", "Returned to Technology Finance", "The agent announces the outcome and offers the next item.", ["d365", "erpmcp", "agent", "teams", "voice"], true),
    S("agent", "audit", "Decision record", "Who, what, checks, comment, Work IQ context used, model and trace ID: written to the audit trail.", ["agent", "cosmos", "appins"]),
  ];

  let step = -1;
  let timer = null;
  let prodView = false;

  // ---------------------------------------------------------------- component diagram
  function anchor(n, side) {
    if (side === "r") return [n.x + n.w, n.y + n.h / 2];
    if (side === "l") return [n.x, n.y + n.h / 2];
    if (side === "t") return [n.x + n.w / 2, n.y];
    return [n.x + n.w / 2, n.y + n.h];
  }

  function edgePath(e) {
    const a = byId[e.a];
    const b = byId[e.b];
    let p1, p2, d;
    if (e.kind === "path") return { d: e.d, mid: [e.lp[0], e.lp[1] + 6] };
    if (e.kind === "v") {
      [p1, p2] = [anchor(a, "b"), anchor(b, "t")];
      d = `M${p1[0]},${p1[1]} L${p2[0]},${p2[1] - 2}`;
    } else if (e.kind === "lv") {
      [p1, p2] = [anchor(a, "l"), anchor(b, "l")];
      d = `M${p1[0]},${p1[1]} C${p1[0] - 34},${p1[1]} ${p2[0] - 34},${p2[1]} ${p2[0] - 2},${p2[1]}`;
      return { d, mid: [p1[0] - 40, (p1[1] + p2[1]) / 2] };
    } else {
      [p1, p2] = a.x < b.x ? [anchor(a, "r"), anchor(b, "l")] : [anchor(a, "l"), anchor(b, "r")];
      const c = Math.max(30, Math.abs(p2[0] - p1[0]) / 2);
      const s = a.x < b.x ? 1 : -1;
      d = `M${p1[0]},${p1[1]} C${p1[0] + c * s},${p1[1]} ${p2[0] - c * s},${p2[1]} ${p2[0]},${p2[1]}`;
    }
    const mid = [(p1[0] + p2[0]) / 2, (p1[1] + p2[1]) / 2];
    return { d, mid };
  }

  function nodeSvg(n) {
    const st = STATUS[n.status];
    const big = n.h > 70;
    return `<g class="a-node st-${n.status}" data-id="${n.id}" tabindex="0">
      <rect class="a-card" x="${n.x}" y="${n.y}" width="${n.w}" height="${n.h}" rx="12"/>
      <image href="${IC(n.icon)}" x="${n.x + 12}" y="${n.y + (n.h - 40) / 2}" width="40" height="40"/>
      <text class="a-title" x="${n.x + 62}" y="${n.y + n.h / 2 - (big ? 6 : 3)}">${esc(n.title)}</text>
      <text class="a-sub" x="${n.x + 62}" y="${n.y + n.h / 2 + (big ? 12 : 14)}">${esc(n.sub)}</text>
      <g class="a-badge ${st.cls}"><rect x="${n.x + n.w - 14 - st.label.length * 5.4}" y="${n.y - 9}" width="${st.label.length * 5.4 + 12}" height="17" rx="8.5"/>
        <text x="${n.x + n.w - 8 - st.label.length * 5.4}" y="${n.y + 3}">${st.label}</text></g>
    </g>`;
  }

  function componentSvg() {
    const colH = { channels: 350, edge: 520, agent: 520, tools: 600, systems: 320 };
    const colBg = COLS.map((c) => `<rect class="a-col" x="${c.x - 14}" y="40" width="${c.w + 28}" height="${colH[c.id]}" rx="16"/>
      <text class="a-colh" x="${c.x}" y="66">${esc(c.title)}</text>`).join("");
    const azure = `<rect class="a-azure" x="276" y="18" width="878" height="${GOV_Y + 130 - 18}" rx="20"/>
      <text class="a-azureh" x="296" y="34">Microsoft Azure \u00b7 UAE North (voice model in East US 2)</text>`;
    const govBand = `<rect class="a-gov" x="286" y="${GOV_Y}" width="858" height="118" rx="14"/>
      <text class="a-colh" x="300" y="${GOV_Y + 20}">Governance, audit & operations \u00b7 every component emits traces; every decision is recorded</text>`;
    const saas = `<text class="a-saash" x="1180" y="400">Microsoft cloud SaaS (customer tenant)</text>`;
    const edgeSvg = edges.map((e) => {
      const { d, mid } = edgePath(e);
      return `<g class="a-edge" data-a="${e.a}" data-b="${e.b}"><path d="${d}" marker-end="url(#arr)"/>${e.label ? `<text class="a-elabel" x="${mid[0]}" y="${mid[1] - 6}">${esc(e.label)}</text>` : ""}</g>`;
    }).join("");
    return `<svg class="a-svg" viewBox="0 0 1460 ${GOV_Y + 140}" role="img" aria-label="Solution architecture diagram">
      <defs><marker id="arr" viewBox="0 0 10 10" refX="9" refY="5" markerWidth="7" markerHeight="7" orient="auto-start-reverse"><path d="M0,0 L10,5 L0,10 z"/></marker></defs>
      ${azure}${colBg}${govBand}${saas}${edgeSvg}${nodes.map(nodeSvg).join("")}</svg>`;
  }

  // ---------------------------------------------------------------- sequence diagram
  const SEQ = { left: 70, top: 92, laneW: 140, rowH: 46 };
  const laneX = (id) => SEQ.left + LANES.findIndex((l) => l[0] === id) * SEQ.laneW + SEQ.laneW / 2;

  function sequenceSvg() {
    const W = SEQ.left + LANES.length * SEQ.laneW + 20;
    const H = SEQ.top + STEPS.length * SEQ.rowH + 30;
    const heads = LANES.map(([id, name, icon], i) => {
      const x = SEQ.left + i * SEQ.laneW;
      return `<g class="s-head"><rect x="${x + 8}" y="10" width="${SEQ.laneW - 16}" height="62" rx="10"/>
        <image href="${IC(icon)}" x="${x + SEQ.laneW / 2 - 14}" y="16" width="28" height="28"/>
        <text x="${x + SEQ.laneW / 2}" y="62">${esc(name)}</text></g>
        <line class="s-life" x1="${x + SEQ.laneW / 2}" y1="72" x2="${x + SEQ.laneW / 2}" y2="${H - 10}"/>`;
    }).join("");
    const rows = STEPS.map((s, i) => {
      const y = SEQ.top + i * SEQ.rowH + 24;
      const x1 = laneX(s.from);
      const x2 = laneX(s.to);
      const lx = (x1 + x2) / 2;
      return `<g class="s-row" data-step="${i}">
        <rect class="s-hit" x="8" y="${y - 22}" width="${W - 16}" height="${SEQ.rowH - 2}" rx="8"/>
        <circle class="s-num" cx="30" cy="${y - 4}" r="12"/><text class="s-numt" x="30" y="${y}">${i + 1}</text>
        <line class="s-msg ${s.ret ? "ret" : ""}" x1="${x1}" y1="${y + 4}" x2="${x2 + (x2 > x1 ? -4 : 4)}" y2="${y + 4}" marker-end="url(#sarr)"/>
        <text class="s-label" x="${lx}" y="${y - 3}">${esc(s.label)}</text></g>`;
    }).join("");
    return `<svg class="s-svg" viewBox="0 0 ${W} ${H}" role="img" aria-label="Approval flow sequence diagram">
      <defs><marker id="sarr" viewBox="0 0 10 10" refX="9" refY="5" markerWidth="7" markerHeight="7" orient="auto-start-reverse"><path d="M0,0 L10,5 L0,10 z"/></marker></defs>
      ${heads}${rows}</svg>`;
  }

  // ---------------------------------------------------------------- interaction
  function setStep(i) {
    step = i;
    const root = $("#archView");
    const s = STEPS[i];
    const active = new Set(s ? s.active : []);
    $$(".a-node", root).forEach((g) => {
      g.classList.toggle("on", active.has(g.dataset.id));
      g.classList.toggle("dim", !!s && !active.has(g.dataset.id));
    });
    $$(".a-edge", root).forEach((g) => {
      const on = !!s && active.has(g.dataset.a) && active.has(g.dataset.b);
      g.classList.toggle("on", on);
      g.classList.toggle("dim", !!s && !on);
    });
    $$(".s-row", root).forEach((g) => g.classList.toggle("on", Number(g.dataset.step) === i));
    $("#flowStep").innerHTML = s
      ? `<div class="fs-n">Step ${i + 1} of ${STEPS.length}</div><div class="fs-t">${esc(s.label)}</div><div class="fs-d">${esc(s.detail)}</div>`
      : `<div class="fs-n">Approval flow</div><div class="fs-t">Voice review of a problem invoice</div>
         <div class="fs-d">Press Play to walk through the flow. Each step lights up the components involved in the architecture above.</div>`;
    $("#flowPrev").disabled = i <= 0;
    $("#flowNext").disabled = i >= STEPS.length - 1;
  }

  function play() {
    if (timer) { stop(); return; }
    $("#flowPlay").innerHTML = `${icon("stop")} Pause`;
    if (step >= STEPS.length - 1) setStep(-1);
    const tick = () => {
      if (step >= STEPS.length - 1) { stop(); return; }
      setStep(step + 1);
      timer = setTimeout(tick, 2600);
    };
    tick();
  }

  function stop() {
    clearTimeout(timer);
    timer = null;
    const play = $("#flowPlay");
    if (play) play.innerHTML = `${icon("sparkle")} Play flow`;
  }

  function showNode(id) {
    const n = byId[id];
    if (!n) return;
    const st = STATUS[n.status];
    $("#archDetail").innerHTML = `<div class="ad-top"><img src="${IC(n.icon)}" alt=""><div><div class="ad-t">${esc(n.title)}</div>
      <span class="a-chip ${st.cls}">${st.label}</span></div></div>
      <div class="ad-h">Role in the solution</div><div class="ad-p">${esc(n.prod)}</div>
      ${prodView ? "" : `<div class="ad-h">In this demo</div><div class="ad-p">${esc(n.demo)}</div>`}`;
  }

  function render() {
    const root = $("#archView");
    root.innerHTML = `
      <section class="arch-hero"><div class="eyebrow">Solution architecture</div>
        <h1>CTSO Approvals Agent on Azure Kubernetes Service</h1>
        <div class="briefing">${icon("sparkle")}<span>One agent across <strong>Dynamics 365 Finance & Operations</strong> (via the ERP MCP server) and the <strong>memo portal</strong>, grounded in the bank's approval guides, enriched with <strong>Work IQ</strong> context and governed end to end. Every decision is signed by a human.</span></div></section>
      <section class="arch-body">
        <div class="panel arch-panel">
          <div class="panel-head"><div><h2>Component architecture</h2><div class="muted small">Official Azure, Dynamics 365 and Microsoft 365 icons \u00b7 select a component for details</div></div>
            <div class="arch-tools"><div class="legend">${Object.values(STATUS).filter((s) => s.cls !== "user").map((s) => `<span class="a-chip ${s.cls}">${s.label}</span>`).join("")}</div>
              <div class="segmented"><button data-v="demo" class="active">Demo view</button><button data-v="prod">Production view</button></div></div></div>
          <div class="arch-grid"><div class="a-wrap">${componentSvg()}</div>
            <aside class="arch-detail" id="archDetail"><div class="ad-h">Select a component</div><div class="ad-p muted">Click any box to see its role in the production design and how this demo implements it.</div></aside></div>
        </div>
        <div class="panel arch-panel">
          <div class="panel-head"><div><h2>Approval flow</h2><div class="muted small">Teams voice review of the Adatum invoice: D365 through MCP, Work IQ context, policy checks, human sign-off</div></div>
            <div class="flow-ctl"><button class="btn outline" id="flowPrev">\u2039 Back</button><button class="btn primary" id="flowPlay"></button><button class="btn outline" id="flowNext">Next \u203a</button></div></div>
          <div class="flow-grid"><div class="s-wrap">${sequenceSvg()}</div><aside class="flow-step" id="flowStep"></aside></div>
        </div>
        <div class="arch-principles">
          <div class="trust-item"><span class="trust-ic">${icon("shield")}</span><div><strong>Human sign-off, always</strong><span>Write tools need an item-bound, single-use token minted only after the user confirms.</span></div></div>
          <div class="trust-item"><span class="trust-ic">${icon("people")}</span><div><strong>Acts as the user</strong><span>D365 and memo actions run on-behalf-of the approver; the agent cannot exceed their DoA.</span></div></div>
          <div class="trust-item"><span class="trust-ic">${icon("check")}</span><div><strong>Deterministic first</strong><span>Thresholds, FX, duplicates and attachments are code with citations; the model explains.</span></div></div>
          <div class="trust-item"><span class="trust-ic">${icon("audit")}</span><div><strong>Traceable</strong><span>Each recommendation and decision is stored with inputs, model version and trace ID.</span></div></div>
        </div>
      </section>`;
    $("#flowPlay").innerHTML = `${icon("sparkle")} Play flow`;
    $("#flowPlay").onclick = play;
    $("#flowPrev").onclick = () => { stop(); setStep(Math.max(0, step - 1)); };
    $("#flowNext").onclick = () => { stop(); setStep(Math.min(STEPS.length - 1, step + 1)); };
    $$(".s-row", root).forEach((g) => (g.onclick = () => { stop(); setStep(Number(g.dataset.step)); }));
    $$(".a-node", root).forEach((g) => {
      g.onclick = () => showNode(g.dataset.id);
      g.onkeydown = (e) => { if (e.key === "Enter") showNode(g.dataset.id); };
    });
    $$(".arch-tools .segmented button", root).forEach((b) => (b.onclick = () => {
      prodView = b.dataset.v === "prod";
      $$(".arch-tools .segmented button", root).forEach((x) => x.classList.toggle("active", x === b));
      root.classList.toggle("prod", prodView);
    }));
    setStep(-1);
  }

  return { render, stop };
})();
