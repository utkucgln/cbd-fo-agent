"use strict";

const T = {
  health: null, rt: null, session: sessionKey("teamsSession"), busy: false, pending: null, lastQueueAt: 0,
  // Realtime voice session
  voice: null,
};
const CONFIRM = /^\W*(yes[,.]?\s*)?(i\s+)?(confirm(ed)?|sign( it| off)?|go ahead and sign)\W*$/i;
const CANCEL = /^\W*(no[,.]?\s*)?(cancel( it| that)?|don'?t do it)\W*$/i;
const cleanTitle = (t) => String(t || "").replace(/^(CAPEX|OPEX) \d{4}_ /, "");

// ---------------------------------------------------------------- shell
function renderShell() {
  const rail = [["bell", "Activity", 3], ["chat", "Chat", 0, true, "chat"], ["people", "Teams"], ["calendar", "Calendar"], ["phone", "Calls"], ["folder", "OneDrive"]];
  $("#rail").innerHTML = rail.map(([ic, label, badge, active, nav]) =>
    `<div class="rail-item ${active ? "active" : ""}" ${nav ? `data-nav="${nav}"` : ""}>${icon(ic)}${badge ? `<span class="badge">${badge}</span>` : ""}<span>${label}</span></div>`).join("")
    + `<div class="rail-sep"></div><div class="rail-item" data-nav="approvals" title="CTSO Approvals Agent"><span class="rail-app">${icon("approvals")}</span><span>Approvals</span></div>`
    + `<div class="rail-item">${icon("apps")}<span>Apps</span></div>`;
  $("#tbGrid").innerHTML = icon("apps");
  $("#tbSearch").innerHTML = `${icon("search")}<span>Search</span>`;
  $("#tbMore").innerHTML = icon("more");
  $("#listTools").innerHTML = icon("more") + icon("search");
  $("#cockpitLink").innerHTML = icon("external");
  $("#vbStop").innerHTML = icon("stop");
  $("#vbEnd").innerHTML = icon("phone");
  $("#ctMic").innerHTML = icon("headset");
  $("#sendBtn").innerHTML = icon("send");
  updateVoiceButtons();
}

function updateVoiceButtons() {
  const on = !!T.voice;
  $("#voiceToggle").classList.toggle("on", on);
  $("#voiceToggle").innerHTML = `${icon("headset")}<span>${on ? "End voice" : "Voice"}</span>`;
  const muted = $("#agentAudio").muted;
  $("#speakToggle").innerHTML = icon(muted ? "mute" : "speaker");
  $("#speakToggle").classList.toggle("on", on && !muted);
  $("#speakToggle").title = muted ? "Agent audio muted" : "Agent audio on";
  const ptt = (T.voice?.mode || localStorage.getItem("voiceMode") || "ptt") === "ptt";
  $("#vbMic").classList.toggle("ptt", ptt);
  $("#vbMic").innerHTML = ptt ? `${icon("mic")}<span>Hold to talk</span>` : icon("mic");
  $("#vbMic").title = ptt ? "Hold to talk (or hold Space)" : "Hands-free: the agent listens continuously";
  notifyDashboard({ type: "voice", on });
}

// ---------------------------------------------------------------- tabs: the Approvals dashboard is embedded like a Teams app tab
const TAB_TITLES = { chat: "Chat", approvals: "Approvals", about: "About" };

function showTab(tab, open) {
  $$("#chTabs [data-tab]").forEach((t) => t.classList.toggle("active", t.dataset.tab === tab));
  $(".conv").classList.toggle("tab-approvals", tab === "approvals");
  $(".conv").classList.toggle("tab-about", tab === "about");
  $("#approvalsPane").hidden = tab !== "approvals";
  $("#aboutPane").hidden = tab !== "about";
  $$("#rail [data-nav]").forEach((r) => r.classList.toggle("active", r.dataset.nav === (tab === "approvals" ? "approvals" : "chat")));
  document.title = `${TAB_TITLES[tab]} | CTSO Approvals Agent | Microsoft Teams (preview)`;
  history.replaceState(null, "", tab === "chat" ? location.pathname : `#${tab}`);
  if (tab === "approvals") {
    const frame = $("#cockpitFrame");
    if (!frame.getAttribute("src")) frame.src = `/?embed=teams${open ? `&open=${encodeURIComponent(`${open.system}:${open.id}`)}` : ""}`;
    else if (open) notifyDashboard({ type: "open", system: open.system, id: open.id });
  }
  if (tab === "chat") scrollDown();
}

function notifyDashboard(msg) {
  const frame = $("#cockpitFrame");
  if (frame?.getAttribute("src")) frame.contentWindow?.postMessage(msg, location.origin);
}

function onDashboardMessage(e) {
  if (e.origin !== location.origin || e.source !== $("#cockpitFrame").contentWindow) return;
  const m = e.data || {};
  if (m.type === "ask") { showTab("chat"); if (m.text) send(m.text); else $("#input").focus(); }
  if (m.type === "decided") sysLine(`Signed on the Approvals tab: ${m.summary}`, "check");
  if (m.type === "ptt") (m.down ? startHold() : endHold());
}

// ---------------------------------------------------------------- messages
function scrollDown() { const th = $("#thread"); th.scrollTop = th.scrollHeight; }

function addMe(text, viaVoice, pending) {
  const el = document.createElement("div");
  el.className = "me";
  el.innerHTML = `<div><div class="meta">${viaVoice ? icon("mic") + "Spoken \u00b7 " : ""}${timeNow()}</div><div class="bubble ${pending ? "pending" : ""}">${esc(text)}</div></div>`;
  $("#thread").appendChild(el);
  scrollDown();
  return el;
}

function addBot({ spoken, note, cardsHtml = "", time = timeNow(), streaming = false }) {
  const el = document.createElement("div");
  el.className = "msg";
  el.innerHTML = `<div class="ci-avatar bot"><span class="bot-glyph"></span></div><div class="msg-body">
    <div class="who"><strong>CTSO Approvals Agent</strong><span class="app-tag">Bot</span><span>${time}</span>
      ${T.voice ? `<span class="speak-chip">${icon("speaker")}voice</span>` : ""}</div>
    <div class="bubble ${streaming ? "streaming" : ""}" ${spoken || note || streaming ? "" : 'style="display:none"'}>
      <div class="spoken">${esc(spoken || "")}</div>${note ? `<div class="note">${md(note)}</div>` : ""}</div>
    <div class="cards">${cardsHtml}</div></div>`;
  $("#thread").appendChild(el);
  $("#lastTime").textContent = time;
  if (spoken || note) $("#lastPrev").textContent = spoken || String(note).replace(/[*#|`]/g, "").slice(0, 80);
  scrollDown();
  return el;
}

function sysLine(text, ic = "headset") {
  $("#thread").insertAdjacentHTML("beforeend", `<div class="sys-line">${icon(ic)}${esc(text)}</div>`);
  scrollDown();
}

function addTyping() {
  const el = document.createElement("div");
  el.className = "msg";
  el.innerHTML = `<div class="ci-avatar bot"><span class="bot-glyph"></span></div><div><div class="who"><strong>CTSO Approvals Agent</strong></div>
    <div class="bubble"><div class="typing"><span></span><span></span><span></span></div></div></div>`;
  $("#thread").appendChild(el);
  scrollDown();
  return el;
}

// ---------------------------------------------------------------- adaptive cards
function routeLine(steps) {
  const mark = { done: "\u2713 ", current: "\u25CF ", missing: "\u2715 ", anomaly: "! ", returned: "\u21A9 ", pending: "" };
  const suffix = { current: " (you)", missing: " missing", anomaly: " - should not be here" };
  return steps.map((s) => `<span class="rs ${s.status}">${mark[s.status] || ""}${esc(s.label)}${suffix[s.status] || ""}</span>`).join('<span class="rs-sep">\u203A</span>');
}

function digestCard(d, items) {
  const attention = items.filter((i) => i.recommendation !== "READY TO APPROVE").slice(0, 3);
  return `<div class="ac"><div class="ac-accent"></div><div class="ac-body">
    <div class="ac-kicker">${icon("bell")}Daily approvals digest \u00b7 08:00</div>
    <div class="ac-title">${d.total} approvals are waiting for you</div>
    <div class="ac-amount">${fmtAed(d.totalAed)}</div>
    <dl class="facts">
      <dt>Ready to approve</dt><dd>${d.readyToApprove.length} items \u00b7 ${fmtAedCompact(d.readyAed)}</dd>
      <dt>Needs attention</dt><dd>${d.flagged.length} items \u00b7 ${fmtAedCompact(d.flaggedAed)}</dd>
      <dt>Past SLA</dt><dd>${d.breached.length ? `<span class="tag bad">${d.breached.length} overdue</span> ` : "None"} ${d.dueToday.length} due today</dd>
    </dl>
    <div class="ac-sub" style="margin-top:8px;font-weight:600;color:var(--ink-2)">Most important</div>
    ${attention.map((i) => `<div class="ac-list-item"><div><div class="t">${esc(i.displayTitle)}</div><div class="s">${esc(i.headline)}</div></div>
      <div><div class="amt">${fmtAedCompact(i.amountAed)}</div><button class="ac-btn ac-mini" data-review="${i.system}|${esc(i.id)}|${esc(i.vendor)} ${esc(i.displayTitle)}">Review</button></div></div>`).join("")}
    </div><div class="ac-actions">
      <button class="ac-btn primary" data-act="voice">${icon("headset")} Brief me by voice</button>
      <button class="ac-btn" data-act="attention">Walk me through attention items</button>
      <button class="ac-btn" data-act="batch">Approve ${d.readyToApprove.length} ready items</button>
    </div></div>`;
}

function queueCard(q) {
  const items = q.items.slice().sort((a, b) => (a.recommendation === "READY TO APPROVE") - (b.recommendation === "READY TO APPROVE")).slice(0, 6);
  return `<div class="ac"><div class="ac-accent"></div><div class="ac-body"><div class="ac-kicker">${icon("approvals")}Waiting at your gate \u00b7 ${q.count} items</div>
    ${items.map((i) => { const r = recInfo(i.recommendation); return `<div class="ac-list-item"><div><div class="t">${esc(i.displayTitle)}</div>
      <div class="s"><span class="tag ${r.tone}">${r.label}</span> ${esc(slaInfo(i).label)} \u00b7 ${esc(i.vendor)}</div></div>
      <div><div class="amt">${fmtAedCompact(i.amountAed)}</div><button class="ac-btn ac-mini" data-review="${i.system}|${esc(i.id)}|${esc(i.vendor)} ${esc(i.displayTitle)}">Review</button></div></div>`; }).join("")}
    </div><div class="ac-actions"><button class="ac-btn link" data-tab="approvals">Open the Approvals dashboard</button></div></div>`;
}

function briefCard(b) {
  const r = recInfo(b.recommendation);
  const correction = b.system === "memo" ? "return" : "requestChange";
  const good = r.tone === "good";
  const list = good
    ? b.highlights.slice(0, 3).map((h) => `<li class="ok">${icon("check")}${esc(h)}</li>`).join("")
    : b.issues.slice(0, 3).map((i) => `<li>${icon("x")}<span>${esc(i.short)}${i.blocking ? ' <span class="tag bad">Blocking</span>' : ""}</span></li>`).join("");
  const sec = b.securityFlags.length ? `<div class="ac-warn">${icon("shield")}Hidden instruction found in ${esc(b.securityFlags[0].title)}; ignored.</div>` : "";
  const work = b.work ? `<div class="ac-work"><img src="/static/icons/m365-lightbulb.svg" alt=""><div><div class="ac-work-k">Work IQ \u00b7 from your Microsoft 365</div>${esc(b.work.insight)}</div></div>` : "";
  const primary = good ? "approve" : correction;
  const secondary = good ? correction : "approve";
  return `<div class="ac ${r.tone}" data-item="${b.system}:${esc(b.item.id)}"><div class="ac-accent"></div><div class="ac-body">
    <div class="ac-kicker">${icon(b.system === "memo" ? "memo" : "invoice")}${b.system === "memo" ? "Memo / LPO" : "Vendor invoice"} \u00b7 ${esc(b.item.reference)}</div>
    <div class="ac-row"><div><div class="ac-title">${esc(b.item.displayTitle)}</div><div class="ac-sub">${esc(b.item.vendor)}</div></div>
      <span class="tag ${r.tone}">${icon(good ? "check" : "alert")}${r.label}</span></div>
    <div class="ac-amount">${fmtAed(b.amountAed)}</div>
    <ul class="ac-issues">${list}</ul>${sec}${work}
    <dl class="facts"><dt>Route</dt><dd class="ac-route">${routeLine(b.routeSteps)}</dd>
      <dt>SLA</dt><dd>${esc(slaInfo(b).label)}</dd>${b.requirements?.length ? `<dt>CTSO checklist</dt><dd>${b.requirementsMet} of ${b.requirements.length} met${b.requirements.some((q) => q.status === "FAIL") ? ` \u00b7 ${b.requirements.filter((q) => q.status === "FAIL").map((q) => esc(q.title)).join(", ")}` : ""}</dd>` : ""}<dt>Checks</dt><dd>${b.checksPassed} of ${b.checksApplicable} passed</dd></dl>
    </div><div class="ac-actions">
      <button class="ac-btn primary" data-sign="${b.system}|${esc(b.item.id)}|${primary}">${ACTION[primary].label}</button>
      <button class="ac-btn ${good ? "danger" : ""}" data-sign="${b.system}|${esc(b.item.id)}|${secondary}">${good ? ACTION[secondary].label : "Approve anyway"}</button>
      <button class="ac-btn link" data-brief="${b.system}|${esc(b.item.id)}">Open full brief</button>
    </div></div>`;
}

function signCard(req) {
  const single = req.items.length === 1;
  const i0 = req.items[0];
  const total = req.items.reduce((a, i) => a + i.amountAed, 0);
  const tone = single && i0.action !== "approve" ? "bad" : "good";
  return `<div class="ac ${tone}" data-conf="${req.confirmationId}"><div class="ac-accent"></div><div class="ac-body">
    <div class="ac-kicker">${icon("approvals")}Sign-off required</div>
    <div class="ac-title">${single ? `${ACTION[i0.action].label}: ${esc(cleanTitle(i0.title))}` : `Approve ${req.items.length} items`}</div>
    <div class="ac-amount">${fmtAed(total)}</div>
    ${single ? `<div class="ac-sub">${esc(i0.vendor)} \u00b7 ${esc(i0.reference)}</div>${i0.warning ? `<div class="ac-warn">${icon("alert")}${esc(i0.warning)}</div>` : ""}
      <div class="ac-note">${esc(i0.comment)}</div>`
      : req.items.map((i) => `<div class="ac-list-item"><div><div class="t">${esc(cleanTitle(i.title))}</div><div class="s">${esc(i.vendor)}</div></div><div class="amt">${fmtAedCompact(i.amountAed)}</div></div>`).join("")}
    </div>
    <div class="ac-sign">${icon("shield")}Executed in your name (${esc(T.health?.upn || "")}) and recorded in the audit trail.</div>
    <div class="voice-hint" ${T.voice ? "" : 'style="display:none"'}>${icon("mic")}Say "confirm" to sign, or "cancel".</div>
    <div class="ac-actions"><button class="ac-btn primary" data-confirm="${req.confirmationId}">Confirm</button><button class="ac-btn" data-cancel="${req.confirmationId}">Cancel</button></div></div>`;
}

function renderCards(r) {
  let html = "";
  const showQueue = r.queue && !r.briefs?.length && !r.confirmations?.length && Date.now() - T.lastQueueAt > 90000;
  if (showQueue) { html += queueCard(r.queue); T.lastQueueAt = Date.now(); }
  (r.briefs || []).forEach((b) => (html += briefCard(b)));
  (r.confirmations || []).forEach((c) => (html += signCard(c)));
  if (r.confirmations?.length) T.pending = r.confirmations.at(-1).confirmationId;
  return html;
}

function wire(root, ctx = {}) {
  $$("[data-review]", root).forEach((b) => (b.onclick = () => {
    const [sys, id, name] = b.dataset.review.split("|");
    if (T.voice) voiceSay(`Review the ${name}.`);
    else send(`Review ${sys} ${id}`);
  }));
  $$("[data-sign]", root).forEach((b) => (b.onclick = () => { const [system, itemId, action] = b.dataset.sign.split("|"); prepareSignOff([{ system, itemId, action, comment: "" }]); }));
  $$("[data-confirm]", root).forEach((b) => (b.onclick = () => confirmSignOff(b.dataset.confirm, false)));
  $$("[data-cancel]", root).forEach((b) => (b.onclick = () => cancelSignOff(b.dataset.cancel)));
  $$("[data-tab]", root).forEach((b) => (b.onclick = () => showTab(b.dataset.tab)));
  $$("[data-brief]", root).forEach((b) => (b.onclick = () => { const [system, id] = b.dataset.brief.split("|"); showTab("approvals", { system, id }); }));
  $$("[data-act]", root).forEach((b) => (b.onclick = () => {
    if (b.dataset.act === "voice") startVoice("The user tapped 'Brief me by voice' on the morning digest. Give your two-sentence briefing now.");
    if (b.dataset.act === "attention") T.voice ? voiceSay("Walk me through the items that need my attention, most urgent first.") : send("Walk me through the items that need my attention, most urgent first.");
    if (b.dataset.act === "batch") prepareSignOff(ctx.items.filter((i) => i.recommendation === "READY TO APPROVE").map((i) => ({ system: i.system, itemId: i.id, action: "approve", comment: "" })));
  }));
}

// ---------------------------------------------------------------- sign-off flow (always executed by the user, never the model)
async function prepareSignOff(items) {
  if (!items.length) return;
  try {
    const req = await api("/api/confirmations", { method: "POST", body: JSON.stringify({ items, sessionId: T.session }) });
    const el = addBot({ note: T.voice ? null : "Please review and sign:", cardsHtml: signCard(req) });
    wire(el);
    T.pending = req.confirmationId;
    if (T.voice) voiceNote(`The user opened a sign-off card to ${req.items.length === 1 ? `${req.items[0].action} ${req.items[0].vendor} - ${cleanTitle(req.items[0].title)}` : `approve ${req.items.length} items`}. Say: "Ready for your sign-off. Say confirm to sign, or cancel."`, true);
  } catch (e) { addBot({ spoken: `I couldn't prepare that: ${e.message}` }); }
}

async function confirmSignOff(id, byVoice) {
  const card = $(`[data-conf="${id}"]`);
  if (!card || !$(".ac-actions", card)) return;
  $$("button", card).forEach((b) => (b.disabled = true));
  try {
    const out = await api(`/api/confirmations/${id}/confirm`, { method: "POST", body: JSON.stringify({ comments: {} }) });
    if (T.pending === id) T.pending = null;
    const done = out.results.filter((r) => r.status === "done");
    const failed = out.results.filter((r) => r.status !== "done");
    const name = (T.health?.approver || "you").replace(/\s*\(.*\)$/, "");
    $(".ac-actions", card).outerHTML = `<div class="ac-done">${icon("check")}Signed by ${esc(name)} at ${timeNow()}${byVoice ? " by voice" : ""} \u00b7 ${done.length} of ${out.results.length} executed</div>`;
    $(".voice-hint", card)?.remove();
    const summary = done.map((r) => `${r.itemId}: ${ACTION[r.action].past}, now with ${(r.result.newStage || r.result.newWorkflowState || "").replace(/^Pending /, "")}`).join("; ");
    notifyDashboard({ type: "refresh" });
    if (T.voice) {
      voiceNote(`Sign-off result: the user ${byVoice ? "said confirm" : "pressed Confirm"} and the app executed it in their name. ${summary || "Nothing executed."}${failed.length ? ` Failed: ${failed.map((f) => f.result.error).join("; ")}` : ""} Announce the result in one sentence and offer the next item that needs attention.`, true);
    } else {
      addBot({ spoken: done.length === 1 ? `Done. ${ACTION[done[0].action].past}; it is now with ${(done[0].result.newStage || done[0].result.newWorkflowState || "").replace(/^Pending /, "")}.` : `Done. ${done.length} items approved and sent to their next approvers.`,
        note: failed.map((f) => `- ${f.itemId}: ${f.result.error}`).join("\n") || null });
    }
  } catch (e) {
    $$("button", card).forEach((b) => (b.disabled = false));
    addBot({ spoken: `That didn't go through: ${e.message}` });
  }
}

async function cancelSignOff(id) {
  const card = $(`[data-conf="${id}"]`);
  if (!card || !$(".ac-actions", card)) return;
  try { await api(`/api/confirmations/${id}/cancel`, { method: "POST" }); } catch { /* already handled */ }
  if (T.pending === id) T.pending = null;
  $(".ac-actions", card).outerHTML = `<div class="ac-done cancelled">${icon("x")}Cancelled \u00b7 nothing was executed</div>`;
  $(".voice-hint", card)?.remove();
  if (T.voice) voiceNote("The user cancelled the sign-off; nothing was executed. Acknowledge in a few words and offer the next item.", true);
}

// ---------------------------------------------------------------- text agent (typed, voice off)
async function send(text) {
  text = (text || "").trim();
  if (!text || T.busy) return;
  if (T.voice) { voiceSay(text, true); return; }
  T.busy = true;
  addMe(text);
  const typing = addTyping();
  try {
    const r = await api("/api/chat", { method: "POST", body: JSON.stringify({ sessionId: T.session, message: text, channel: "teams" }) });
    typing.remove();
    const el = addBot({ spoken: r.speech || "", note: r.reply, cardsHtml: renderCards(r) });
    wire(el);
  } catch (e) {
    typing.remove();
    addBot({ spoken: `Sorry, something went wrong: ${e.message}` });
  } finally { T.busy = false; }
}

// ---------------------------------------------------------------- realtime voice (gpt-realtime over WebRTC)
function setVoiceState(state, text) {
  const bar = $("#voiceBar");
  bar.classList.remove("listening", "thinking", "speaking", "connecting");
  if (state !== "idle") bar.classList.add(state);
  const idle = T.voice?.mode === "handsfree" ? "Listening" : "Ready \u00b7 hold Space to talk";
  const labels = { connecting: "Connecting...", idle, listening: "You are speaking", thinking: "Thinking...", speaking: "Speaking" };
  $("#vbState").textContent = labels[state] || state;
  if (text !== undefined) $("#vbTranscript").textContent = text;
}

function rtSend(ev) { if (T.voice?.dc?.readyState === "open") T.voice.dc.send(JSON.stringify(ev)); }

// The model rejects response.create while another response is active, so queue it.
function requestResponse() {
  if (!T.voice) return;
  if (T.voice.active) T.voice.wantResponse = true;
  else { T.voice.wantResponse = false; rtSend({ type: "response.create" }); }
}

function voiceNote(text, respond) {
  rtSend({ type: "conversation.item.create", item: { type: "message", role: "system", content: [{ type: "input_text", text }] } });
  if (respond) requestResponse();
}

function voiceSay(text, echo = true) {
  if (!T.voice) return;
  if (echo) addMe(text, false);
  rtSend({ type: "conversation.item.create", item: { type: "message", role: "user", content: [{ type: "input_text", text }] } });
  requestResponse();
}

function turnEl() {
  const v = T.voice;
  if (!v.turn) { v.turn = addBot({ streaming: true }); v.turnText = ""; }
  return v.turn;
}

async function startVoice(openingNote) {
  if (T.voice) { if (openingNote) voiceNote(openingNote, true); return; }
  if (!T.rt?.configured) { addBot({ spoken: "Voice is not configured. Run setup-azure.ps1 to discover the realtime deployment." }); return; }
  const mode = localStorage.getItem("voiceMode") || "ptt";
  const v = (T.voice = { started: Date.now(), active: false, wantResponse: false, turn: null, turnText: "", pendingMe: null, mode, holding: false });
  $("#voiceBar").classList.add("show");
  $("#vbModel").textContent = `${T.rt.deployment} \u00b7 ${T.rt.voice}`;
  setVoiceState("connecting", "Setting up a secure voice session...");
  updateVoiceButtons();
  try {
    // Browser noise suppression on, auto-gain off (it amplifies room noise), plus a high-pass filter for hum and rumble.
    v.raw = await navigator.mediaDevices.getUserMedia({ audio: { echoCancellation: true, noiseSuppression: true, autoGainControl: false, channelCount: 1 } });
    v.ctx = new AudioContext();
    const hp = v.ctx.createBiquadFilter();
    hp.type = "highpass";
    hp.frequency.value = 120;
    v.micA = v.ctx.createAnalyser();
    v.micA.fftSize = 512;
    const dst = v.ctx.createMediaStreamDestination();
    v.ctx.createMediaStreamSource(v.raw).connect(hp);
    hp.connect(v.micA);
    hp.connect(dst);
    v.track = dst.stream.getAudioTracks()[0];
    v.track.enabled = mode === "handsfree";
    v.pc = new RTCPeerConnection();
    v.pc.ontrack = (e) => { $("#agentAudio").srcObject = e.streams[0]; v.remote = e.streams[0]; startMeters(); };
    v.pc.addTrack(v.track, dst.stream);
    v.dc = v.pc.createDataChannel("oai-events");
    v.dc.onmessage = (e) => onRealtimeEvent(JSON.parse(e.data));
    v.dc.onopen = () => {
      applyMode(v.mode);
      sysLine(`Voice session started \u00b7 ${T.rt.deployment} \u00b7 connected in ${((Date.now() - v.started) / 1000).toFixed(1)}s`);
      voiceNote(openingNote || "Session started: the user opened voice mode. Give your two-sentence briefing now.", true);
      v.timer = setInterval(() => { const s = Math.floor((Date.now() - v.started) / 1000); $("#vbTimer").textContent = `${String(Math.floor(s / 60)).padStart(2, "0")}:${String(s % 60).padStart(2, "0")}`; }, 1000);
    };
    v.pc.onconnectionstatechange = () => { if (["failed", "disconnected"].includes(v.pc.connectionState)) { sysLine("Voice connection lost", "alert"); stopVoice(); } };
    const offer = await v.pc.createOffer();
    await v.pc.setLocalDescription(offer);
    const ans = await api("/api/realtime/session", { method: "POST", body: JSON.stringify({ sdp: offer.sdp }) });
    v.callId = ans.callId;
    v.handsFree = ans.handsFreeTurnDetection;
    v.display = new Set(ans.displayTools);
    await v.pc.setRemoteDescription({ type: "answer", sdp: ans.sdp });
  } catch (e) {
    const msg = e.name === "NotAllowedError" ? "Microphone access is blocked. Allow it in the address bar and try again." : e.message;
    addBot({ spoken: `I couldn't start the voice session. ${msg}` });
    stopVoice(true);
  }
}

function applyMode(mode) {
  const v = T.voice;
  localStorage.setItem("voiceMode", mode);
  $$("#vbMode button").forEach((b) => b.classList.toggle("on", b.dataset.mode === mode));
  if (!v) return;
  v.mode = mode;
  v.track.enabled = mode === "handsfree";
  rtSend({ type: "session.update", session: { type: "realtime", audio: { input: { turn_detection: mode === "handsfree" ? v.handsFree : null } } } });
  rtSend({ type: "input_audio_buffer.clear" });
  updateVoiceButtons();
  setVoiceState("idle", mode === "handsfree" ? "Hands-free: just talk. Background noise may interrupt." : "Hold Space or the button while you speak, release to send.");
}

// Push-to-talk: only audio captured while the key is held is sent, and only if it contains speech energy.
function startHold() {
  const v = T.voice;
  if (!v || v.mode !== "ptt" || v.holding) return;
  v.holding = true;
  v.holdAt = Date.now();
  v.voiced = 0;
  if (v.active || $("#voiceBar").classList.contains("speaking")) interrupt();
  rtSend({ type: "input_audio_buffer.clear" });
  v.track.enabled = true;
  $("#vbMic").classList.add("holding");
  setVoiceState("listening", "...");
}

function endHold() {
  const v = T.voice;
  if (!v || !v.holding) return;
  v.holding = false;
  $("#vbMic").classList.remove("holding");
  // Keep the mic open briefly so the end of the last word is not clipped.
  setTimeout(() => {
    if (T.voice !== v || v.holding) return;
    v.track.enabled = false;
    const held = Date.now() - v.holdAt;
    if (held < 350 || v.voiced < 8) {
      rtSend({ type: "input_audio_buffer.clear" });
      setVoiceState("idle", held < 350 ? "Hold the key while you speak." : "I didn't hear any speech. Try again a little closer to the mic.");
      return;
    }
    rtSend({ type: "input_audio_buffer.commit" });
    v.pendingMe = addMe("...", true, true);
    setVoiceState("thinking");
    requestResponse();
  }, 220);
}

function stopVoice(silent) {
  const v = T.voice;
  if (!v) return;
  clearInterval(v.timer);
  cancelAnimationFrame(v.raf);
  try { v.dc?.close(); } catch { /* closing */ }
  try { v.pc?.close(); } catch { /* closing */ }
  v.raw?.getTracks().forEach((t) => t.stop());
  v.ctx?.close();
  T.voice = null;
  $("#voiceBar").classList.remove("show");
  $$(".voice-hint").forEach((h) => (h.style.display = "none"));
  if (!silent) sysLine(`Voice session ended \u00b7 ${$("#vbTimer").textContent}`);
  $("#vbTimer").textContent = "00:00";
  updateVoiceButtons();
  api("/api/realtime/prepare", { method: "POST" }).catch(() => {});
}

function interrupt() {
  rtSend({ type: "response.cancel" });
  rtSend({ type: "output_audio_buffer.clear" });
}

function startMeters() {
  const v = T.voice;
  if (!v || v.outA) return;
  v.outA = v.ctx.createAnalyser();
  v.outA.fftSize = 512;
  v.ctx.createMediaStreamSource(v.remote).connect(v.outA);
  const bars = $$("#vbOrb span");
  const buf = new Float32Array(512);
  const rms = (a) => { a.getFloatTimeDomainData(buf); let s = 0; for (const x of buf) s += x * x; return Math.sqrt(s / buf.length); };
  const tick = () => {
    if (T.voice !== v) return;
    const mic = v.track.enabled ? rms(v.micA) : 0;
    if (v.holding && mic > 0.02) v.voiced++;
    const l = Math.min(1, Math.max(rms(v.outA) * 6, mic * 8));
    bars.forEach((b, i) => (b.style.height = `${6 + l * [14, 22, 28, 22, 14][i] * (0.75 + Math.random() * 0.5)}px`));
    v.raf = requestAnimationFrame(tick);
  };
  $("#vbOrb").classList.add("live");
  tick();
}

// Whisper hallucinates these on noise or silence.
const JUNK = /^\W*(thank you( (so much|very much))?( for watching)?|thanks for watching|please subscribe|subtitles by.*|you|bye|uh+|um+|hmm+|music)?\W*$/i;

async function onRealtimeEvent(ev) {
  const v = T.voice;
  if (!v) return;
  switch (ev.type) {
    case "input_audio_buffer.speech_started":
      if (v.mode === "handsfree") setVoiceState("listening", "...");
      break;
    case "input_audio_buffer.speech_stopped":
      if (v.mode === "handsfree") { setVoiceState("thinking"); v.pendingMe = addMe("...", true, true); }
      break;
    case "conversation.item.input_audio_transcription.completed": {
      const text = (ev.transcript || "").trim();
      const me = v.pendingMe;
      v.pendingMe = null;
      if (JUNK.test(text)) {
        // Noise, not speech: drop it from the conversation and stop any reply it triggered.
        me?.remove();
        rtSend({ type: "conversation.item.delete", item_id: ev.item_id });
        if (v.active) { interrupt(); v.turn?.remove(); v.turn = null; }
        setVoiceState("idle", "Ignored background noise.");
        break;
      }
      if (me) { const b = $(".bubble", me); b.textContent = text; b.classList.remove("pending"); }
      $("#vbTranscript").textContent = text;
      if (T.pending && CONFIRM.test(text)) confirmSignOff(T.pending, true);
      else if (T.pending && CANCEL.test(text)) cancelSignOff(T.pending);
      break;
    }
    case "conversation.item.input_audio_transcription.failed":
      if (v.pendingMe) { $(".bubble", v.pendingMe).textContent = "(voice)"; v.pendingMe = null; }
      break;
    case "response.created":
      v.active = true;
      v.turn = null;
      break;
    case "response.output_audio_transcript.delta": {
      const el = turnEl();
      v.turnText += ev.delta;
      $(".bubble", el).style.display = "";
      $(".spoken", el).textContent = v.turnText;
      $("#vbTranscript").textContent = v.turnText;
      scrollDown();
      break;
    }
    case "output_audio_buffer.started":
      setVoiceState("speaking");
      break;
    case "output_audio_buffer.stopped":
    case "output_audio_buffer.cleared":
      if (!v.active) setVoiceState("idle");
      break;
    case "response.done": {
      v.active = false;
      const resp = ev.response || {};
      if (v.turn) {
        $(".bubble", v.turn).classList.remove("streaming");
        if (v.turnText) $("#lastPrev").textContent = v.turnText;
      }
      if (resp.status === "failed") addBot({ spoken: `Voice error: ${resp.status_details?.error?.message || "the response failed"}` });
      const out = resp.output || [];
      const calls = out.filter((o) => o.type === "function_call");
      if (calls.length) {
        const spoke = out.some((o) => o.type === "message");
        const results = [];
        for (const c of calls) results.push(await runVoiceTool(c));
        v.turn = null;
        // Display-only tools already got their spoken answer in this turn; skip the extra model round trip.
        if (!spoke || calls.some((c) => !v.display?.has(c.name)) || results.some((r) => !r.ok)) {
          setVoiceState("thinking");
          requestResponse();
          return;
        }
      }
      if (v.wantResponse) requestResponse();
      if (!$("#voiceBar").classList.contains("speaking")) setVoiceState("idle");
      break;
    }
    case "error":
      if (!/no active response|already has an active response|buffer|not found/i.test(ev.error?.message || "")) console.warn("Realtime error", ev.error);
      break;
    default:
      break;
  }
}

async function runVoiceTool(call) {
  try {
    const r = await api("/api/realtime/tool", { method: "POST", body: JSON.stringify({ sessionId: T.session, name: call.name, arguments: call.arguments }) });
    const html = renderCards(r);
    if (html) {
      const el = turnEl();
      $(".cards", el).insertAdjacentHTML("beforeend", html);
      $(".bubble", el).classList.remove("streaming");
      wire(el);
      scrollDown();
    }
    rtSend({ type: "conversation.item.create", item: { type: "function_call_output", call_id: call.call_id, output: r.output } });
    return r;
  } catch (e) {
    rtSend({ type: "conversation.item.create", item: { type: "function_call_output", call_id: call.call_id, output: JSON.stringify({ error: e.message }) } });
    return { ok: false };
  }
}

// ---------------------------------------------------------------- init
async function init() {
  if (IN_TEAMS) {
    document.body.classList.add("in-teams");
    await teamsInit();
    // The dashboard frame cannot reach the Teams SDK; it asks this page to refresh the session.
    window.addEventListener("message", async (e) => {
      if (e.origin !== location.origin || e.data?.type !== "reauth") return;
      try { await teamsSignIn(); e.source.postMessage({ type: "reauthed", ok: true }, location.origin); }
      catch (err) { e.source.postMessage({ type: "reauthed", ok: false, error: err.message }, location.origin); }
    });
  }
  renderShell();
  try { [T.health, T.rt] = await Promise.all([api("/api/health"), api("/api/realtime/status")]); } catch { /* shown below */ }
  const name = (T.health?.approver || "CTSO").replace(/\s*\(.*\)$/, "");
  $("#me").textContent = name.split(/\s+/).map((p) => p[0]).slice(0, 2).join("").toUpperCase();
  $("#me").title = T.health ? `${T.health.approver} (${T.health.upn})` : "";

  $("#thread").innerHTML = `<div class="day">Today</div>`;
  const [digest, inbox] = await Promise.all([api("/api/digest"), api("/api/inbox")]);
  const el = addBot({ note: `${greeting()}, ${esc(name)}. Your approvals digest is ready.`, cardsHtml: digestCard(digest, inbox.items), time: "08:00" });
  wire(el, { digest, items: inbox.items });

  $("#compose").onsubmit = (e) => { e.preventDefault(); const v = $("#input").value; $("#input").value = ""; $("#input").style.height = "auto"; send(v); };
  $("#input").addEventListener("keydown", (e) => { if (e.key === "Enter" && !e.shiftKey) { e.preventDefault(); $("#compose").requestSubmit(); } });
  $("#input").addEventListener("input", (e) => { e.target.style.height = "auto"; e.target.style.height = Math.min(e.target.scrollHeight, 140) + "px"; });
  $("#voiceToggle").onclick = () => (T.voice ? stopVoice() : startVoice());
  $("#ctMic").onclick = () => (T.voice ? null : startVoice());
  $("#speakToggle").onclick = () => { $("#agentAudio").muted = !$("#agentAudio").muted; updateVoiceButtons(); };
  $("#vbMic").addEventListener("pointerdown", (e) => { e.preventDefault(); $("#vbMic").setPointerCapture(e.pointerId); startHold(); });
  $("#vbMic").addEventListener("pointerup", endHold);
  $("#vbMic").addEventListener("pointercancel", endHold);
  $$("#vbMode button").forEach((b) => (b.onclick = () => applyMode(b.dataset.mode)));
  $("#vbStop").onclick = interrupt;
  $("#vbEnd").onclick = () => stopVoice();
  const typing = () => document.activeElement === $("#input");
  document.addEventListener("keydown", (e) => { if (e.code === "Space" && T.voice && !typing()) { e.preventDefault(); if (!e.repeat) startHold(); } });
  document.addEventListener("keyup", (e) => { if (e.code === "Space" && T.voice && !typing()) { e.preventDefault(); endHold(); } });
  window.addEventListener("blur", endHold);
  window.addEventListener("beforeunload", () => stopVoice(true));
  applyMode(localStorage.getItem("voiceMode") || "ptt");
  $$("#chTabs [data-tab]").forEach((t) => (t.onclick = () => showTab(t.dataset.tab)));
  $$("#rail [data-nav]").forEach((r) => (r.onclick = () => showTab(r.dataset.nav)));
  $("#cockpitFrame").addEventListener("load", () => notifyDashboard({ type: "voice", on: !!T.voice }));
  window.addEventListener("message", onDashboardMessage);
  const startTab = location.hash.slice(1);
  if (TAB_TITLES[startTab]) showTab(startTab);
  if (T.rt?.configured) api("/api/realtime/prepare", { method: "POST" }).catch(() => {});
}

init();
