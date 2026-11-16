"use strict";

const S = { health: null, items: [], digest: null, filter: "all", current: null, cpSession: sessionKey("cockpitSession"), busy: false, hostVoice: false };
// Embedded as the Approvals tab of the Teams app: the Teams chat is the Copilot, so questions go to the host.
const EMBED = new URLSearchParams(location.search).get("embed") === "teams" && window.parent !== window;
const toHost = (msg) => EMBED && window.parent.postMessage(msg, location.origin);

const FILTERS = [
  { id: "all", label: "All", test: () => true },
  { id: "attention", label: "Needs attention", test: (i) => i.recommendation !== "READY TO APPROVE" },
  { id: "ready", label: "Ready to approve", test: (i) => i.recommendation === "READY TO APPROVE" },
  { id: "overdue", label: "Overdue", test: (i) => i.slaStatus === "breached" },
  { id: "memo", label: "Memos", test: (i) => i.system === "memo" },
  { id: "invoice", label: "Invoices", test: (i) => i.system === "invoice" },
];

const SUGGESTIONS = [
  "What needs my attention today?",
  "Brief me on memo IT/26/06-20417",
  "Why should I not approve invoice INV-DEMO-0007?",
  "Who must approve a AED 520K single-source memo, and what must be attached?",
  "Approve all the clean invoices under 50K",
];

// ---------------------------------------------------------------- bootstrap
async function init() {
  $("#teamsLink").innerHTML = `${icon("chat")} Teams preview`;
  $("#auditBtn").innerHTML = icon("audit");
  $("#resetBtn").innerHTML = icon("refresh");
  $("#logoutBtn").innerHTML = icon("logout");
  $("#logoutBtn").onclick = async () => { const r = await api("/api/logout", { method: "POST" }).catch(() => ({})); location.href = r.signOutUrl || "/login"; };
  $("#askBtn").innerHTML = `${icon("sparkle")} Ask Copilot`;
  $("#cpNew").innerHTML = icon("refresh");
  $("#cpClose").innerHTML = icon("x");
  $("#auditClose").innerHTML = icon("x");
  $("#cpSend").innerHTML = icon("send");
  $$(".trust-ic").forEach((el) => (el.innerHTML = icon(el.dataset.ic)));
  $("#today").textContent = longDate();
  $("#greeting").textContent = greeting();

  $("#askBtn").onclick = () => openCopilot();
  $("#cpClose").onclick = closeCopilot;
  $("#cpNew").onclick = newConversation;
  $("#auditBtn").onclick = openAudit;
  $("#auditClose").onclick = () => closePanel("#audit");
  $("#resetBtn").onclick = resetDemo;
  $("#batchBtn").onclick = openBatch;
  $("#scrim").onclick = closeAll;
  $("#cpForm").onsubmit = (e) => { e.preventDefault(); sendCopilot($("#cpInput").value); };
  $("#cpInput").addEventListener("keydown", (e) => { if (e.key === "Enter" && !e.shiftKey) { e.preventDefault(); $("#cpForm").requestSubmit(); } });
  $("#cpInput").addEventListener("input", (e) => { e.target.style.height = "auto"; e.target.style.height = Math.min(e.target.scrollHeight, 120) + "px"; });
  document.addEventListener("keydown", (e) => { if (e.key === "Escape") closeTopmost(); });
  if (EMBED) initEmbed();

  renderSuggestions();
  renderWelcome();
  try {
    S.health = await api("/api/health");
    const name = S.health.approver.replace(/\s*\(.*\)$/, "");
    $("#avatar").textContent = name.split(/\s+/).map((p) => p[0]).slice(0, 2).join("").toUpperCase();
    $("#avatar").title = `${S.health.approver} - ${S.health.upn}`;
    $("#statusPill").classList.add(S.health.agentConfigured ? "ok" : "off");
    $("#statusText").textContent = S.health.agentConfigured ? `Copilot online \u00b7 ${S.health.model}` : "Copilot offline \u00b7 checks only";
    $("#cpModel").textContent = S.health.agentConfigured ? `${S.health.model} \u00b7 Azure OpenAI` : "Not configured - set AZURE_OPENAI_ENDPOINT";
    if (S.health.live || S.health.authMode === "entra") $("#resetBtn").hidden = true;
  } catch (e) { toast(e.message, true); }
  await refresh();
  window.addEventListener("hashchange", route);
  route();
  const deep = new URLSearchParams(location.search).get("open");
  if (deep) { const [system, id] = deep.split(/:(.+)/); if (system && id) openBrief(system, id); }
}

async function refresh() {
  const [digest, inbox] = await Promise.all([api("/api/digest"), api("/api/inbox")]);
  S.digest = digest;
  S.items = inbox.items;
  renderBriefing();
  renderKpis();
  renderFilters();
  renderQueue();
  api("/api/nightly").then(renderOvernight).catch(() => ($("#overnight").hidden = true));
}

// ---------------------------------------------------------------- views
let archRendered = false;
function route() {
  const viewName = { "#architecture": "architecture", "#rules": "rules" }[location.hash] || "approvals";
  const arch = viewName === "architecture";
  $("#approvalsView").hidden = viewName !== "approvals";
  $("#archView").hidden = !arch;
  $("#rulesView").hidden = viewName !== "rules";
  $$("#topTabs a").forEach((a) => a.classList.toggle("active", a.dataset.view === viewName));
  if (arch && !archRendered) { ARCH.render(); archRendered = true; }
  if (viewName === "rules") RULES.render();
  if (viewName !== "approvals") closeAll();
  if (!arch) ARCH.stop();
  window.scrollTo(0, 0);
}

// ---------------------------------------------------------------- hero + KPIs
function renderBriefing() {
  const d = S.digest;
  const parts = [];
  if (!d.total) {
    $("#briefing").innerHTML = `${icon("sparkle")}<span>Your desk is clear. Nothing is waiting at the CTSO gate.</span>`;
  } else {
    parts.push(`<strong>${d.total} decisions</strong> are waiting for you, worth <strong>${fmtAedCompact(d.totalAed)}</strong>.`);
    const bits = [];
    if (d.readyToApprove.length) bits.push(`<strong>${d.readyToApprove.length}</strong> are ready to approve`);
    if (d.flagged.length) bits.push(`<strong>${d.flagged.length}</strong> need your attention${d.securityFlags.length ? " (one with a security flag)" : ""}`);
    if (d.breached.length) bits.push(`<strong>${d.breached.length}</strong> ${d.breached.length > 1 ? "are" : "is"} past the two-day SLA`);
    if (bits.length) parts.push(bits.length > 1 ? bits.slice(0, -1).join(", ") + " and " + bits.at(-1) + "." : bits[0] + ".");
    $("#briefing").innerHTML = `${icon("sparkle")}<span>${parts.join(" ")}</span>`;
  }
  const ready = d.readyToApprove.length;
  $("#batchBtn").disabled = !ready;
  $("#batchBtn").innerHTML = `${icon("check")} ${ready ? `Approve ${ready} ready item${ready > 1 ? "s" : ""}` : "Nothing ready to approve"}`;
}

function renderKpis() {
  const d = S.digest;
  const tiles = [
    { f: "all", tone: "", ic: "approvals", label: "Awaiting your decision", value: d.total, sub: `<strong>${fmtAedCompact(d.totalAed)}</strong> \u00b7 ${d.memos} memos, ${d.invoices} invoices` },
    { f: "ready", tone: "good", ic: "check", label: "Ready to approve", value: d.readyToApprove.length, sub: `<strong>${fmtAedCompact(d.readyAed)}</strong> \u00b7 all blocking checks passed` },
    { f: "attention", tone: "bad", ic: "alert", label: "Needs attention", value: d.flagged.length, sub: `<strong>${fmtAedCompact(d.flaggedAed)}</strong> \u00b7 returns, changes, anomalies` },
  ];
  $("#kpis").innerHTML = tiles.map((t) => `
    <button class="kpi ${t.tone} ${S.filter === t.f ? "active" : ""}" data-f="${t.f}">
      <div class="kpi-label">${icon(t.ic)}${t.label}</div>
      <div class="kpi-value">${t.value}</div>
      <div class="kpi-sub">${t.sub}</div>
    </button>`).join("");
  $$("#kpis .kpi").forEach((el) => (el.onclick = () => setFilter(el.dataset.f)));
}

function renderFilters() {
  $("#filters").innerHTML = FILTERS.map((f) => {
    const n = S.items.filter(f.test).length;
    return `<button data-f="${f.id}" class="${S.filter === f.id ? "active" : ""}">${f.label}<span class="count">${n}</span></button>`;
  }).join("");
  $$("#filters button").forEach((b) => (b.onclick = () => setFilter(b.dataset.f)));
}

function setFilter(f) {
  S.filter = f;
  renderKpis();
  renderFilters();
  renderQueue();
}

// ---------------------------------------------------------------- queue
function renderQueue() {
  const f = FILTERS.find((x) => x.id === S.filter) || FILTERS[0];
  const rows = S.items.filter(f.test);
  if (!rows.length) {
    $("#queue").innerHTML = `<div class="empty">${icon("check")}<div><strong>All clear</strong></div><div class="small">Nothing in this view.</div></div>`;
    return;
  }
  $("#queue").innerHTML = rows.map((it) => {
    const r = recInfo(it.recommendation);
    const s = slaInfo(it);
    const typeWord = it.system === "memo" ? "Memo" : "Invoice";
    const sub = [it.vendor, typeWord, it.category, it.reference].filter(Boolean).map(esc).join(" \u00b7 ");
    return `<div class="row ${r.tone}" data-key="${it.system}:${esc(it.id)}" tabindex="0">
      <span class="bar"></span>
      <span class="type-ic ${it.system}">${icon(it.system === "memo" ? "memo" : "invoice")}</span>
      <div style="min-width:0"><div class="row-title">${esc(it.displayTitle)}</div><div class="row-sub">${sub}</div></div>
      <div class="verdict"><span class="pill ${r.tone}">${icon(r.tone === "good" ? "check" : "alert")}${r.label}</span>
        <span class="verdict-why" title="${esc(it.headline)}">${it.securityFlag ? icon("shield") + " " : ""}${esc(it.headline)}</span>
        ${it.workInsight ? `<span class="work-hint" title="${esc(it.workInsight)}"><img src="/static/icons/m365-lightbulb.svg" alt="">Work IQ: ${esc(it.workInsight)}</span>` : ""}</div>
      <div class="sla-cell"><span class="sla ${s.tone}">${icon("clock")}${s.label}</span></div>
      <div class="amount">${fmtAed(it.amountAed)}<small>${it.checksPassed}/${it.checksApplicable} checks passed</small></div>
      <span class="chev">${icon("chevron")}</span>
    </div>`;
  }).join("");
  $$("#queue .row").forEach((el) => {
    const [system, id] = el.dataset.key.split(/:(.+)/);
    el.onclick = () => openBrief(system, id);
    el.onkeydown = (e) => { if (e.key === "Enter") openBrief(system, id); };
  });
}

// ---------------------------------------------------------------- overnight review (nightly review job)
const NIGHTLY_STEPS = [
  ["clock", "02:00 scheduled run", "A Kubernetes CronJob on AKS starts the nightly review. Read-only: it never approves or changes anything."],
  ["link", "Whole pipeline, all gates", "Reads every open invoice and memo at every approval step, all active POs and the paid history, through the ERP MCP server and the memo portal MCP server."],
  ["shield", "Checks + portfolio detectors", "Re-runs the policy checks, then looks across items: PO commitment and run-rate, contract expiry, PO allocation, SLA forecast and workflow routing."],
  ["sparkle", "Executive summary", "The findings are summarised by the bank's Azure OpenAI deployment through the same governed endpoint the agent uses."],
  ["bell", "Ready at 08:00", "Findings are stored with the run time, shown here with links to the affected items, and recorded in the audit trail."],
];

function renderOvernight(n) {
  const sev = { high: ["bad", "High"], medium: ["warn", "Medium"], info: ["neutral", "Info"] };
  const when = new Date(n.ranAt).toLocaleString("en-GB", { weekday: "short", day: "numeric", month: "short", hour: "2-digit", minute: "2-digit" });
  const sc = n.scanned;
  const mode = n.mode === "scheduled" ? "Scheduled run" : "On-demand run";
  $("#overnight").innerHTML = `
    <div class="panel-head"><div>
      <h2>${icon("clock")}Overnight review <span class="pill neutral">${mode}</span></h2>
      <div class="muted small">Nightly review \u00b7 ${esc(when)} \u00b7 scanned ${sc.invoices} invoices, ${sc.memos} memos, ${sc.purchaseOrders} POs and ${sc.historicalInvoices} paid invoices \u00b7 read-only</div></div>
      <button class="btn outline" id="ovHow">${icon("sparkle")}How it works</button></div>
    ${n.summary ? `<div class="work-insight"><div>${esc(n.summary)}</div></div>` : ""}
    <div class="ov-design" id="ovDesign" hidden>${NIGHTLY_STEPS.map(([ic, t, d], i) => `<div class="ov-step"><span class="ov-n">${i + 1}</span><div><strong>${icon(ic)}${esc(t)}</strong><span>${esc(d)}</span></div></div>`).join("")}</div>
    <div class="ov-list">${n.findings.length ? n.findings.map((f) => `
      <div class="ov-item ${sev[f.severity][0]}"><span class="bar"></span><div>
        <div class="ov-top"><span class="pill ${sev[f.severity][0]}">${sev[f.severity][1]}</span><span class="ov-det">${esc(f.detector)}</span></div>
        <div class="ov-title">${esc(f.title)}</div><div class="ov-detail">${esc(f.detail)}</div>
        <div class="ov-action">${icon("chevron")}${esc(f.action)}</div>
        ${f.items.length ? `<div class="ov-items">${f.items.map((it) => `<button class="chip" data-open="${it.system}:${esc(it.id)}">${esc(it.label)}</button>`).join("")}</div>` : ""}
      </div></div>`).join("") : `<div class="empty">${icon("check")}<div><strong>Nothing found overnight</strong></div></div>`}</div>`;
  $("#ovHow").onclick = () => { $("#ovDesign").hidden = !$("#ovDesign").hidden; };
  $$("#overnight [data-open]").forEach((b) => { const [system, id] = b.dataset.open.split(/:(.+)/); b.onclick = () => openBrief(system, id); });
}

// ---------------------------------------------------------------- decision brief
async function openBrief(system, id) {
  closeCopilot(true);
  openPanel("#drawer");
  $("#drawerBody").innerHTML = `<div class="skeleton" style="width:40%"></div><div class="skeleton" style="width:80%;height:28px;margin-top:18px"></div>
    <div class="skeleton" style="width:30%;height:34px;margin-top:16px"></div><div class="skeleton" style="width:100%;height:90px;margin-top:20px"></div>`;
  $("#drawerFoot").innerHTML = "";
  try {
    const data = await api(`/api/items/${system}/${encodeURIComponent(id)}`);
    S.current = { system, id, ...data };
    renderBrief();
  } catch (e) {
    $("#drawerBody").innerHTML = `<div class="empty">${esc(e.message)}</div>`;
  }
}

function renderRoute(steps) {
  const ic = { done: "check", current: "dot", missing: "alert", anomaly: "alert", returned: "x", pending: "" };
  const label = (st) => (st.status === "current" ? `${st.label} \u00b7 you` : st.status === "missing" ? `${st.label} \u00b7 missing` : st.status === "anomaly" ? `${st.label} \u00b7 should not be here` : st.label);
  return `<div class="route">${steps.map((st, i) => `<div class="step ${st.status}">${i ? '<span class="link"></span>' : ""}<span class="node">${ic[st.status] ? icon(ic[st.status]) : ""}${esc(label(st))}</span></div>`).join("")}</div>`;
}

function renderBrief() {
  const { system, detail, checks: c, draft, work } = S.current;
  const r = recInfo(c.recommendation);
  const s = slaInfo(c);
  const attachments = system === "memo" ? detail.Attachments : detail.attachments;
  const typeWord = system === "memo" ? "Memo / LPO" : "Vendor invoice";
  const meta = [c.item.category, c.item.typeLabel].filter(Boolean);
  const link = system === "invoice" && c.item.memoId ? `<span class="pill neutral">${icon("link")}Memo ${esc(c.item.memoId)} \u2192 PO ${esc(c.item.purchaseOrder)}</span>`
    : system === "invoice" && !c.item.purchaseOrder ? `<span class="pill warn">${icon("alert")}No PO \u00b7 approved by email</span>` : "";
  const isBad = r.tone !== "good";
  const recWhy = isBad ? c.headline : `${c.checksPassed} of ${c.checksApplicable} applicable checks passed against the bank's guides.`;
  const reqIcon = { PASS: "check", FAIL: "x", WARN: "alert", "N/A": "dot" };
  const checklist = c.requirements ? `<div class="section"><h3>CTSO approval checklist \u00b7 ${c.requirementsMet} of ${c.requirements.length} met</h3>
    <div class="reqs">${c.requirements.map((q) => `<div class="req ${q.status === "N/A" ? "NA" : q.status}" title="${esc(q.requirement)}">
      <span class="req-ic">${icon(reqIcon[q.status])}</span><div><div class="req-t">${esc(q.title)}</div>
      <div class="req-e">${esc(q.evidence)} <span class="cite">${esc(q.citation)}</span></div></div></div>`).join("")}</div></div>` : "";

  const issues = c.issues.length ? `<div class="section"><h3>${isBad ? "What needs fixing" : "For your awareness"}</h3>${c.issues.map((i, n) => `
      <div class="issue ${i.status === "WARN" ? "warn" : ""}"><span class="n">${n + 1}</span><div>
        <div class="issue-title">${esc(i.short)} ${i.blocking ? '<span class="pill bad">Blocking</span>' : i.status === "WARN" ? '<span class="pill warn">Advisory</span>' : '<span class="pill neutral">Non-blocking</span>'}</div>
        <div class="issue-detail">${esc(i.detail)} <span class="cite">${esc(i.citation)}</span></div></div></div>`).join("")}</div>` : "";
  const highlights = c.highlights.length ? `<div class="section"><h3>${isBad ? "What is in order" : "Why it is ready"}</h3><div class="highlights">${c.highlights.map((h) => `<div class="hl">${icon("check")}${esc(h)}</div>`).join("")}</div></div>` : "";
  const security = c.securityFlags.map((f) => `<div class="security">${icon("shield")}<div><strong>Security notice.</strong> ${esc(f.title)} contains hidden instruction-like text ("${esc(f.matches[0])}"). Copilot treated it as data and ignored it.</div></div>`).join("");
  const workIcon = { email: "m365-mail", meeting: "m365-calendar", chat: "m365-teams-chat", file: "m365-documents" };
  const workHtml = work?.signals?.length ? `<div class="section"><h3>Work context from your Microsoft 365 <span class="pill neutral">${esc(work.source || "Work IQ")}</span></h3>
    ${work.insight ? `<div class="work-insight"><img src="/static/icons/m365-lightbulb.svg" alt=""><div>${esc(work.insight)}<div class="muted tiny">Context only. The recommendation is based on the policy checks.</div></div></div>` : ""}
    ${work.signals.map((s) => `<div class="work-sig"><img src="/static/icons/${workIcon[s.kind] || "m365-documents"}.svg" alt=""><div><div class="ws-top"><strong>${esc(s.title)}</strong><span class="muted tiny">${esc(s.app)}${s.when ? ` \u00b7 ${new Date(s.when).toLocaleString("en-GB", { day: "numeric", month: "short", hour: "2-digit", minute: "2-digit" })}` : ""}</span></div>
      <div class="muted small">${esc(s.from)}</div><div class="ws-snip">${esc(s.snippet)}</div></div></div>`).join("")}</div>` : "";

  $("#drawerBody").innerHTML = `
    <div class="drawer-top"><div class="crumbs">${icon(system === "memo" ? "memo" : "invoice")}${typeWord} \u00b7 ${esc(c.item.reference)} \u00b7 ${esc(c.item.id)}</div>
      <button class="icon-btn subtle" id="drawerClose" title="Close">${icon("x")}</button></div>
    <div class="d-title">${esc(c.item.displayTitle)}</div>
    <div class="d-vendor">${esc(c.item.vendor)}</div>
    <div class="d-amount-row"><span class="d-amount">${fmtAed(c.amountAed)}</span><span class="sla ${s.tone}">${icon("clock")}${s.label}${c.sla ? ` \u00b7 ${c.sla.daysAtStage} working day${c.sla.daysAtStage === 1 ? "" : "s"} at your gate` : ""}</span></div>
    <div class="d-meta">${meta.map((m) => `<span class="pill neutral">${esc(m)}</span>`).join("")}${link}</div>

    <div class="rec-banner ${r.tone}">${icon(r.tone === "good" ? "check" : "alert")}<div>
      <div class="rec-kicker">Copilot recommends</div><div class="rec-title">${r.label}</div><div class="rec-text">${esc(recWhy)}</div></div></div>
    ${security}
    ${checklist}
    ${issues}
    ${workHtml}
    ${highlights}
    <div class="section"><h3>Approval route</h3>${renderRoute(c.routeSteps)}</div>
    <div class="section"><h3>Supporting documents</h3><div class="docs">${attachments.map((a) => `<a class="doc" href="/api/documents/${encodeURIComponent(a.DocRef)}" target="_blank" rel="noopener">${icon("doc")}<span>${esc(a.Title)}<br><small>${esc(a.DocType)}</small></span></a>`).join("")}</div></div>
    <div class="section"><details class="evidence"><summary><span>All ${c.checks.length} checks with evidence</span><span class="muted small">${c.summary.PASS} passed \u00b7 ${c.summary.FAIL} failed \u00b7 ${c.summary.WARN} warnings \u00b7 ${c.summary["N/A"]} n/a</span></summary>
      <table class="checks">${c.checks.map((k) => `<tr><td>${k.id}</td><td><span class="sdot ${k.status === "N/A" ? "NA" : k.status}">${k.status}</span></td><td><strong>${esc(k.check)}</strong><br><span class="muted">${esc(k.evidence)}</span> <span class="cite">${esc(k.citation)}</span></td></tr>`).join("")}</table></details></div>
    <div class="section"><h3>${draft.recommendedAction === "approve" ? "Approval note" : "Drafted note to the initiator"}</h3><textarea class="note" id="note">${esc(draft.comment)}</textarea>
      <div class="muted tiny" style="margin-top:6px">Drafted by Copilot from the findings. Edit freely. It is recorded with your decision.</div></div>`;
  $("#drawerClose").onclick = () => closePanel("#drawer");

  const correction = system === "memo" ? "return" : "requestChange";
  const recommended = draft.recommendedAction;
  const approveBtn = `<button class="btn ${recommended === "approve" ? "good" : "outline"}" id="actApprove">${icon("check")}${recommended === "approve" ? "Approve" : "Approve anyway"}</button>`;
  const correctBtn = `<button class="btn ${recommended !== "approve" ? "bad" : "outline"}" id="actCorrect">${icon("x")}${ACTION[correction].label}</button>`;
  $("#drawerFoot").innerHTML = `<div class="grow"><button class="btn text" id="askAbout">${icon("sparkle")}Ask Copilot about this</button></div>
    ${recommended === "approve" ? correctBtn + approveBtn : approveBtn + correctBtn}`;
  const noteFor = (action) => {
    const v = $("#note").value.trim();
    if (action === recommended) return v;
    return action === "approve" ? "Approved after CTSO review." : "Returned for clarification. Please contact the CTSO office.";
  };
  $("#actApprove").onclick = () => requestSignOff([{ system, itemId: c.item.id, action: "approve", comment: noteFor("approve") }]);
  $("#actCorrect").onclick = () => requestSignOff([{ system, itemId: c.item.id, action: correction, comment: noteFor(correction) }]);
  $("#askAbout").onclick = () => { closePanel("#drawer"); openCopilot(`Brief me on ${system} ${c.item.reference}`); };
}

// ---------------------------------------------------------------- sign-off
async function requestSignOff(items) {
  try {
    const req = await api("/api/confirmations", { method: "POST", body: JSON.stringify({ items, sessionId: S.cpSession }) });
    showSignOff(req);
  } catch (e) { toast(e.message, true); }
}

function showSignOff(req) {
  const single = req.items.length === 1;
  const total = req.items.reduce((a, i) => a + i.amountAed, 0);
  const first = req.items[0];
  const verb = single ? ACTION[first.action].label : `Approve ${req.items.length} items`;
  const tone = single ? ACTION[first.action].tone : "good";
  const name = (S.health?.approver || "you").replace(/\s*\(.*\)$/, "");
  $("#modal").innerHTML = `<div class="modal" role="dialog" aria-modal="true">
    <div class="modal-head"><div class="muted small">Sign-off required</div><h3>${single ? esc(ACTION[first.action].label) : `Approve ${req.items.length} items \u00b7 ${fmtAed(total)}`}</h3></div>
    <div class="modal-body">
      ${req.items.map((i) => `<div class="m-item"><div class="m-item-top"><div><div class="m-item-title">${esc(i.title.replace(/^(CAPEX|OPEX) \d{4}_ /, ""))}</div>
        <div class="muted small">${esc(i.vendor)} \u00b7 ${esc(i.reference)}</div></div><div class="mini-amount">${fmtAed(i.amountAed)}</div></div>
        ${i.warning ? `<div class="override">${icon("alert")}${esc(i.warning)}</div>` : ""}
        ${single ? `<textarea class="note" data-key="${esc(i.system)}:${esc(i.itemId)}" style="margin-top:10px;min-height:90px">${esc(i.comment)}</textarea>` : `<div class="m-comment">${esc(i.comment)}</div>`}</div>`).join("")}
      <div class="signline">${icon("shield")}<span>Executed in your name (<strong>${esc(S.health?.upn || "")}</strong>) and recorded in the audit trail. Copilot cannot act without this sign-off.</span></div>
    </div>
    <div class="modal-foot"><button class="btn outline" id="mCancel">Cancel</button><button class="btn ${tone}" id="mOk">${icon("check")}Sign as ${esc(name)} &amp; ${esc(verb.toLowerCase())}</button></div></div>`;
  $("#modal").classList.add("show");
  $("#mCancel").onclick = async () => {
    $("#modal").classList.remove("show");
    await api(`/api/confirmations/${req.confirmationId}/cancel`, { method: "POST" }).catch(() => {});
    toast("Cancelled. Nothing was executed.");
  };
  $("#mOk").onclick = async () => {
    $("#mOk").disabled = true;
    $("#mOk").innerHTML = `<span class="dots"><span></span><span></span><span></span></span> Signing...`;
    const comments = {};
    $$("#modal textarea[data-key]").forEach((t) => (comments[t.dataset.key] = t.value));
    try {
      const out = await api(`/api/confirmations/${req.confirmationId}/confirm`, { method: "POST", body: JSON.stringify({ comments }) });
      $("#modal").classList.remove("show");
      const done = out.results.filter((r) => r.status === "done");
      const failed = out.results.filter((r) => r.status !== "done");
      done.forEach((r) => $(`.row[data-key="${r.system}:${CSS.escape(r.itemId)}"]`)?.classList.add("leaving"));
      if (done.length === 1) {
        const r = done[0];
        toast(`${ACTION[r.action].past} \u00b7 now with ${r.result.newStage || r.result.newWorkflowState}`);
      } else if (done.length) toast(`${done.length} items approved and moved to their next approver`);
      failed.forEach((r) => toast(`${r.itemId}: ${r.result.error}`, true));
      if (done.length) toHost({ type: "decided", summary: done.map((r) => `${r.itemId} ${ACTION[r.action].past.toLowerCase()}`).join(", ") });
      closePanel("#drawer");
      markConfirmationCard(req.confirmationId, out);
      setTimeout(refresh, 380);
    } catch (e) {
      $("#mOk").disabled = false;
      $("#mOk").textContent = "Try again";
      toast(e.message, true);
    }
  };
}

function openBatch() {
  const ready = S.items.filter((i) => i.recommendation === "READY TO APPROVE");
  $("#modal").innerHTML = `<div class="modal" role="dialog" aria-modal="true">
    <div class="modal-head"><div class="muted small">Batch approval</div><h3>Approve items Copilot marked ready</h3></div>
    <div class="modal-body"><div class="muted small" style="margin-bottom:8px">Each item passed every blocking check. Untick anything you want to review individually.</div>
      ${ready.map((i) => `<label class="batch-row"><input type="checkbox" checked data-key="${i.system}:${esc(i.id)}" data-amt="${i.amountAed}">
        <div><div class="m-item-title">${esc(i.displayTitle)}</div><div class="muted small">${esc(i.vendor)} \u00b7 ${i.system === "memo" ? "Memo" : "Invoice"} \u00b7 ${esc(slaInfo(i).label)}${i.flags.length ? " \u00b7 note: " + esc(i.headline.split(" - note: ")[1] || "") : ""}</div></div>
        <div class="mini-amount">${fmtAed(i.amountAed)}</div></label>`).join("")}
      <div class="batch-total"><span id="bCount"></span><span id="bTotal"></span></div></div>
    <div class="modal-foot"><button class="btn outline" id="bCancel">Cancel</button><button class="btn good" id="bNext">Continue to sign-off</button></div></div>`;
  const update = () => {
    const sel = $$("#modal input:checked");
    $("#bCount").textContent = `${sel.length} selected`;
    $("#bTotal").textContent = fmtAed(sel.reduce((a, el) => a + Number(el.dataset.amt), 0));
    $("#bNext").disabled = !sel.length;
  };
  $$("#modal input").forEach((el) => (el.onchange = update));
  update();
  $("#modal").classList.add("show");
  $("#bCancel").onclick = () => $("#modal").classList.remove("show");
  $("#bNext").onclick = () => {
    const items = $$("#modal input:checked").map((el) => { const [system, itemId] = el.dataset.key.split(/:(.+)/); return { system, itemId, action: "approve", comment: "" }; });
    requestSignOff(items);
  };
}

// ---------------------------------------------------------------- Copilot
function renderSuggestions() {
  $("#cpSuggest").innerHTML = SUGGESTIONS.map((s) => `<button class="chip">${esc(s)}</button>`).join("");
  $$("#cpSuggest .chip").forEach((b) => (b.onclick = () => sendCopilot(b.textContent)));
}
function renderWelcome() {
  $("#cpThread").innerHTML = `<div class="welcome"><div class="cp-orb"></div><h3>How can I help with today's approvals?</h3>
    <div class="muted small">I review memos and invoices against the bank's approval guides, explain what matters, and prepare decisions for your sign-off.</div></div>`;
}
function openCopilot(prompt) {
  if (EMBED) { closePanel("#drawer"); toHost({ type: "ask", text: prompt || "" }); return; }
  closePanel("#drawer", true);
  openPanel("#copilot");
  setTimeout(() => $("#cpInput").focus(), 250);
  if (prompt) sendCopilot(prompt);
}
function closeCopilot(keepScrim) { closePanel("#copilot", keepScrim); }
async function newConversation() {
  await api(`/api/chat/${S.cpSession}/reset`, { method: "POST" }).catch(() => {});
  sessionStorage.removeItem("cockpitSession");
  S.cpSession = sessionKey("cockpitSession");
  renderWelcome();
  $("#cpSuggest").style.display = "";
}

const THINKING = ["Reading the item and its attachments", "Running policy checks", "Linking memo, PO and invoice", "Consulting the approval guides", "Preparing your brief"];

async function sendCopilot(text) {
  text = (text || "").trim();
  if (!text || S.busy) return;
  S.busy = true;
  $("#cpInput").value = "";
  $("#cpInput").style.height = "auto";
  $("#cpSend").disabled = true;
  $(".welcome")?.remove();
  $("#cpSuggest").style.display = "none";
  const thread = $("#cpThread");
  thread.insertAdjacentHTML("beforeend", `<div class="msg-user">${esc(text)}</div>`);
  const think = document.createElement("div");
  think.className = "msg-ai";
  think.innerHTML = `<div class="thinking-row"><span class="dots"><span></span><span></span><span></span></span><span class="tt">${THINKING[0]}...</span></div>`;
  thread.appendChild(think);
  thread.scrollTop = thread.scrollHeight;
  $(".cp-head .cp-orb").classList.add("thinking");
  let k = 0;
  const timer = setInterval(() => { k = (k + 1) % THINKING.length; $(".tt", think).textContent = THINKING[k] + "..."; }, 2600);
  try {
    const r = await api("/api/chat", { method: "POST", body: JSON.stringify({ sessionId: S.cpSession, message: text, channel: "web" }) });
    think.innerHTML = `<div class="bubble">${md(r.reply)}</div>${renderCards(r)}
      <div class="msg-meta">${icon("sparkle")}${r.toolCalls.length} tool call${r.toolCalls.length === 1 ? "" : "s"} \u00b7 ${(r.latencyMs / 1000).toFixed(1)}s \u00b7 trace ${esc(r.traceId)}</div>`;
    wireCards(think, r);
  } catch (e) {
    think.innerHTML = `<div class="bubble">${icon("alert")} ${esc(e.message)}</div>`;
  } finally {
    clearInterval(timer);
    $(".cp-head .cp-orb").classList.remove("thinking");
    S.busy = false;
    $("#cpSend").disabled = false;
    thread.scrollTop = thread.scrollHeight;
  }
}

function renderCards(r) {
  let html = "";
  if (r.queue && !r.briefs.length && !r.confirmations.length) {
    const items = r.queue.items.slice().sort((a, b) => (a.recommendation === "READY TO APPROVE") - (b.recommendation === "READY TO APPROVE")).slice(0, 6);
    html += `<div class="mini"><div class="mini-sub" style="margin-bottom:6px">${r.queue.count} items at your gate</div>${items.map((i) => {
      const ri = recInfo(i.recommendation);
      return `<div class="mini-q" data-open="${i.system}:${esc(i.id)}"><div><div class="mini-title">${esc(i.displayTitle)}</div><div class="mini-sub">${esc(i.headline)}</div></div>
        <div style="text-align:right"><div class="mini-amount">${fmtAedCompact(i.amountAed)}</div><span class="pill ${ri.tone}">${ri.label}</span></div></div>`;
    }).join("")}</div>`;
  }
  for (const b of r.briefs) {
    const ri = recInfo(b.recommendation);
    html += `<div class="mini"><div class="mini-top"><div><div class="mini-sub">${b.system === "memo" ? "Memo" : "Invoice"} \u00b7 ${esc(b.item.reference)}</div>
      <div class="mini-title">${esc(b.item.displayTitle)}</div><div class="mini-sub">${esc(b.item.vendor)}</div></div><div class="mini-amount">${fmtAed(b.amountAed)}</div></div>
      <div class="mini-why"><span class="pill ${ri.tone}">${ri.label}</span> ${esc(b.headline)}</div>
      ${renderRoute(b.routeSteps)}
      <div class="mini-actions"><button class="btn outline" data-open="${b.system}:${esc(b.item.id)}">${icon("doc")}Open decision brief</button></div></div>`;
  }
  for (const c of r.confirmations) {
    const total = c.items.reduce((a, i) => a + i.amountAed, 0);
    html += `<div class="mini" data-conf="${c.confirmationId}"><div class="mini-top"><div><div class="mini-sub">Sign-off prepared</div>
      <div class="mini-title">${c.items.length === 1 ? `${ACTION[c.items[0].action].label}: ${esc(c.items[0].title.replace(/^(CAPEX|OPEX) \d{4}_ /, ""))}` : `Approve ${c.items.length} items`}</div></div>
      <div class="mini-amount">${fmtAed(total)}</div></div>
      ${c.items.length > 1 ? `<div class="mini-why">${c.items.map((i) => esc(i.title)).join(" \u00b7 ")}</div>` : ""}
      <div class="mini-actions"><button class="btn good" data-sign="${c.confirmationId}">${icon("check")}Review &amp; sign</button></div></div>`;
  }
  return html;
}

function wireCards(root, r) {
  $$("[data-open]", root).forEach((el) => {
    const [system, id] = el.dataset.open.split(/:(.+)/);
    el.onclick = () => openBrief(system, id);
  });
  $$("[data-sign]", root).forEach((el) => {
    const req = r.confirmations.find((c) => c.confirmationId === el.dataset.sign);
    el.onclick = () => showSignOff(req);
  });
}

function markConfirmationCard(id, out) {
  const card = $(`[data-conf="${id}"]`);
  if (!card) return;
  const done = out.results.filter((x) => x.status === "done").length;
  $(".mini-actions", card).innerHTML = `<span class="pill good">${icon("check")}Signed \u00b7 ${done} of ${out.results.length} executed</span>`;
}

// ---------------------------------------------------------------- audit
async function openAudit() {
  openPanel("#audit");
  $("#auditList").innerHTML = `<div class="skeleton" style="width:100%;height:60px"></div>`;
  const { events } = await api("/api/audit?limit=300");
  const shown = events.filter((e) => e.event !== "tool_call");
  const iconFor = { decision: "check", ai: "sparkle", request: "approvals", cancel: "x", chat: "chat", system: "refresh", tool: "apps" };
  $("#auditList").innerHTML = shown.length ? shown.map((e) => {
    const h = humanizeAudit(e);
    const t = new Date(e.ts);
    return `<div class="tl ${h.kind}"><span class="tl-ic">${icon(iconFor[h.kind] || "dot")}</span><div><div class="tl-title">${esc(h.title)}</div>
      <div class="tl-detail">${esc(h.detail)}</div><div class="tl-time">${t.toLocaleString("en-GB", { hour: "2-digit", minute: "2-digit", day: "numeric", month: "short" })}${e.traceId ? ` \u00b7 trace ${esc(e.traceId)}` : ""}</div></div></div>`;
  }).join("") : `<div class="empty">No activity yet.</div>`;
}

async function resetDemo() {
  if (!confirm("Reset all demo data and the audit trail?")) return;
  await api("/api/reset", { method: "POST" });
  closeAll();
  await newConversation();
  await refresh();
  toast("Demo data reset");
}

// ---------------------------------------------------------------- panels + toasts
function initEmbed() {
  document.body.classList.add("embed");
  $("#askBtn").innerHTML = `${icon("chat")} Ask in chat`;
  window.addEventListener("message", (e) => {
    if (e.origin !== location.origin || e.source !== window.parent) return;
    const m = e.data || {};
    if (m.type === "open") openBrief(m.system, m.id);
    if (m.type === "refresh") refresh();
    if (m.type === "voice") S.hostVoice = !!m.on;
  });
  // Push-to-talk keeps working while the dashboard has focus.
  const typing = () => ["INPUT", "TEXTAREA", "SELECT"].includes(document.activeElement?.tagName);
  const ptt = (down) => (e) => {
    if (e.code !== "Space" || !S.hostVoice || typing()) return;
    e.preventDefault();
    if (!e.repeat) toHost({ type: "ptt", down });
  };
  document.addEventListener("keydown", ptt(true));
  document.addEventListener("keyup", ptt(false));
}

function openPanel(sel) {
  $(sel).classList.add("open");
  $(sel).setAttribute("aria-hidden", "false");
  $("#scrim").classList.add("show");
}
function closePanel(sel, keepScrim) {
  $(sel).classList.remove("open");
  $(sel).setAttribute("aria-hidden", "true");
  if (!keepScrim && !$$(".drawer.open, .copilot.open").length) $("#scrim").classList.remove("show");
}
function closeAll() { ["#drawer", "#copilot", "#audit"].forEach((s) => closePanel(s)); }
function closeTopmost() {
  if ($("#modal").classList.contains("show")) { $("#mCancel, #bCancel")?.click(); return; }
  const open = ["#copilot", "#audit", "#drawer"].find((s) => $(s).classList.contains("open"));
  if (open) closePanel(open);
}
function toast(msg, err) {
  const el = document.createElement("div");
  el.className = "toast" + (err ? " err" : "");
  el.innerHTML = `${icon(err ? "alert" : "check")}<span>${esc(msg)}</span>`;
  $("#toasts").appendChild(el);
  setTimeout(() => el.remove(), 4200);
}

init();
