"use strict";
// Shared helpers for the executive cockpit and the Teams preview.

const $ = (sel, root = document) => root.querySelector(sel);
const $$ = (sel, root = document) => [...root.querySelectorAll(sel)];
const esc = (s) => String(s ?? "").replace(/[&<>"']/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c]));

const fmtAed = (n) => "AED " + Number(n).toLocaleString("en-US", { maximumFractionDigits: 0 });
function fmtAedCompact(n) {
  const v = Number(n);
  if (v >= 1e6) return `AED ${(v / 1e6).toFixed(v >= 1e7 ? 1 : 2)}M`;
  if (v >= 1e3) return `AED ${Math.round(v / 1e3)}K`;
  return `AED ${Math.round(v)}`;
}
function spokenAed(n) {
  const v = Number(n);
  if (v >= 1e6) return `${(v / 1e6).toFixed(2).replace(/\.?0+$/, "")} million dirhams`;
  if (v >= 1e3) return `${Math.round(v / 1e3)} thousand dirhams`;
  return `${Math.round(v)} dirhams`;
}
const longDate = (d = new Date()) => d.toLocaleDateString("en-GB", { weekday: "long", day: "numeric", month: "long", year: "numeric" });
const timeNow = () => new Date().toLocaleTimeString("en-GB", { hour: "2-digit", minute: "2-digit" });
const greeting = () => { const h = new Date().getHours(); return h < 12 ? "Good morning" : h < 17 ? "Good afternoon" : "Good evening"; };

const REC = {
  "READY TO APPROVE": { label: "Ready to approve", tone: "good", verb: "approve" },
  "REVIEW CAREFULLY": { label: "Needs your judgement", tone: "warn", verb: "review" },
  "RETURN": { label: "Return to initiator", tone: "bad", verb: "return" },
  "REQUEST CHANGE": { label: "Request change", tone: "bad", verb: "request a change" },
};
const recInfo = (r) => REC[r] || { label: r, tone: "neutral" };

function slaInfo(it) {
  const s = it.slaStatus || it.sla?.slaStatus;
  const days = it.daysAtStage ?? it.sla?.daysAtStage ?? 0;
  if (s === "breached") { const over = Math.max(1, days - 2); return { label: `${over} day${over > 1 ? "s" : ""} overdue`, tone: "bad" }; }
  if (s === "due_today") return { label: "Due today", tone: "warn" };
  if (s === "on_track") return { label: days === 0 ? "Arrived today" : "Due tomorrow", tone: "good" };
  return { label: "-", tone: "neutral" };
}

const ACTION = {
  approve: { label: "Approve", past: "Approved", tone: "good" },
  return: { label: "Return to initiator", past: "Returned", tone: "bad" },
  requestChange: { label: "Request change", past: "Change requested", tone: "bad" },
};

const ICON_PATHS = {
  check: "M5 12.5l4.5 4.5L19 7.5",
  x: "M6 6l12 12M18 6L6 18",
  alert: "M12 3.8l8.7 15.2H3.3z M12 10v4.2 M12 16.9v.2",
  clock: "M12 3.5a8.5 8.5 0 1 0 0 17 8.5 8.5 0 0 0 0-17z M12 7.5V12l3 2",
  shield: "M12 3l7.5 3v5.5c0 4.5-3.2 8.2-7.5 9.5-4.3-1.3-7.5-5-7.5-9.5V6z M9 12l2 2 4-4",
  doc: "M7 3h7l5 5v13H7z M14 3v5h5",
  memo: "M7 3h7l5 5v13H7z M14 3v5h5 M9.5 12.5h7 M9.5 16h5",
  invoice: "M6 3h12v18l-2-1.4-2 1.4-2-1.4-2 1.4-2-1.4L6 21z M9 8h6 M9 11.5h6 M9 15h4",
  chevron: "M9 6l6 6-6 6",
  sparkle: "M12 3l1.8 5.2L19 10l-5.2 1.8L12 17l-1.8-5.2L5 10l5.2-1.8z M18.5 15.5l.8 2.2 2.2.8-2.2.8-.8 2.2-.8-2.2-2.2-.8 2.2-.8z",
  send: "M4 12l16-8-6 16-2.5-6.5z M11.5 13.5L20 4",
  mic: "M12 3.5a3 3 0 0 1 3 3v5.5a3 3 0 0 1-6 0V6.5a3 3 0 0 1 3-3z M6 11.5a6 6 0 0 0 12 0 M12 17.5v3",
  audit: "M4 6h11 M4 12h7 M4 18h6 M17 12.5a4 4 0 1 0 0 8 4 4 0 0 0 0-8z M17 14.5v2l1.3 1",
  refresh: "M20 11a8 8 0 1 0-2.3 5.7 M20 4.5V11h-6.5",
  external: "M14 4h6v6 M20 4l-9 9 M18 14v5H5V6h5",
  speaker: "M4 9.5h3.5L13 5v14l-5.5-4.5H4z M16.5 8.5a5 5 0 0 1 0 7 M19 6a8.5 8.5 0 0 1 0 12",
  mute: "M4 9.5h3.5L13 5v14l-5.5-4.5H4z M17 9.5l5 5 M22 9.5l-5 5",
  stop: "M7 7h10v10H7z",
  bell: "M6 16v-5a6 6 0 0 1 12 0v5l1.5 2h-15z M10 20.5h4",
  chat: "M4 5h16v11H9.5L5 20v-4H4z",
  people: "M9 11a3 3 0 1 0 0-6 3 3 0 0 0 0 6z M3.5 19c.6-3 2.8-5 5.5-5s4.9 2 5.5 5 M16 10.5a2.5 2.5 0 1 0 0-5 M17 14c2 .4 3.3 2 3.7 5",
  calendar: "M4 6h16v14H4z M4 10h16 M8 3.5v4 M16 3.5v4",
  phone: "M6 4h3l1.5 4-2 1.5a11 11 0 0 0 6 6l1.5-2 4 1.5v3a2 2 0 0 1-2 2A16 16 0 0 1 4 6a2 2 0 0 1 2-2z",
  folder: "M3.5 6.5h6l2 2h9v10.5h-17z",
  apps: "M5 5h5v5H5z M14 5h5v5h-5z M5 14h5v5H5z M14 14h5v5h-5z",
  more: "M6 12h.01 M12 12h.01 M18 12h.01",
  search: "M10.5 4a6.5 6.5 0 1 0 0 13 6.5 6.5 0 0 0 0-13z M15.5 15.5L20 20",
  approvals: "M5 4h14v16H5z M8.5 12l2.5 2.5L16 9.5",
  headset: "M4.5 14v-2a7.5 7.5 0 0 1 15 0v2 M4.5 14h3v5h-3z M16.5 14h3v5h-3z",
  link: "M10 14a4 4 0 0 0 5.7 0l3-3a4 4 0 0 0-5.7-5.7l-1 1 M14 10a4 4 0 0 0-5.7 0l-3 3a4 4 0 0 0 5.7 5.7l1-1",
  logout: "M14 4h5v16h-5 M10 8l-4 4 4 4 M6 12h10",
  dot: "M12 11.9v.2",
  plus: "M12 5v14 M5 12h14",
  trash: "M4.5 7h15 M9.5 7V4.5h5V7 M6.5 7l1 13h9l1-13 M10 11v5.5 M14 11v5.5",
  edit: "M4 20h4L19 9l-4-4L4 16z M13.5 6.5l4 4",
  lock: "M6 11h12v9H6z M8.5 11V8a3.5 3.5 0 0 1 7 0v3",
  unlock: "M6 11h12v9H6z M8.5 11V8a3.5 3.5 0 0 1 6.8-1.2",
  rules: "M9 6h11 M9 12h11 M9 18h11 M4 6l1 1 2-2 M4 12l1 1 2-2 M4 18l1 1 2-2",
};
const icon = (name, cls = "") =>
  `<svg class="ic ${cls}" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.7" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><path d="${ICON_PATHS[name] || ""}"/></svg>`;

// Teams tab (AUTH_MODE=entra): the page signs in silently with Teams SSO. Frames of the same tab share the flag.
const IN_TEAMS = (() => {
  if (new URLSearchParams(location.search).get("host") === "teams") sessionStorage.setItem("inTeams", "1");
  return sessionStorage.getItem("inTeams") === "1";
})();
let teamsReady = null;
function teamsInit() {
  if (!IN_TEAMS || !window.microsoftTeams) return Promise.resolve(false);
  return (teamsReady ||= microsoftTeams.app.initialize().then(() => true, () => false));
}
async function teamsSignIn() {
  if (!(await teamsInit())) {
    // A nested frame (the dashboard tab) asks the Teams page that owns the SDK to refresh the session.
    if (window.parent === window) throw new Error("Teams SSO is not available.");
    return new Promise((resolve, reject) => {
      const done = (e) => { if (e.origin === location.origin && e.data?.type === "reauthed") { removeEventListener("message", done); e.data.ok ? resolve() : reject(new Error(e.data.error || "Sign-in failed")); } };
      addEventListener("message", done);
      window.parent.postMessage({ type: "reauth" }, location.origin);
      setTimeout(() => { removeEventListener("message", done); reject(new Error("Sign-in timed out")); }, 20000);
    });
  }
  const token = await microsoftTeams.authentication.getAuthToken();
  const res = await fetch("/api/auth/teams", { method: "POST", headers: { Authorization: `Bearer ${token}` } });
  if (!res.ok) { const b = await res.json().catch(() => ({})); throw new Error(b.detail || "Teams sign-in failed"); }
}

async function api(path, opts = {}, retried = false) {
  const res = await fetch(path, { headers: { "Content-Type": "application/json" }, ...opts });
  if (res.status === 401 && !path.startsWith("/api/login")) {
    if (IN_TEAMS && !retried) {
      try { await teamsSignIn(); } catch (e) {
        document.body.innerHTML = `<div style="max-width:520px;margin:15vh auto;font:15px/1.5 'Segoe UI',sans-serif;text-align:center"><h2 style="font-weight:600">Can't sign you in</h2><p>${esc(e.message)}</p></div>`;
        throw e;
      }
      return api(path, opts, true);
    }
    location.href = `/login?next=${encodeURIComponent(location.pathname + location.search + location.hash)}`;
    throw new Error("Signing in again...");
  }
  const body = await res.json().catch(() => ({}));
  if (!res.ok) throw new Error(body.detail || res.statusText);
  return body;
}

// Minimal Markdown renderer that escapes everything first.
function mdInline(s) {
  return esc(s)
    .replace(/`([^`]+)`/g, "<code>$1</code>")
    .replace(/\*\*([^*]+)\*\*/g, "<strong>$1</strong>")
    .replace(/(^|[^*])\*([^*\s][^*]*)\*/g, "$1<em>$2</em>")
    .replace(/\(((?:D[123]|Check catalogue)[^)]{0,40})\)/g, '<span class="cite">$1</span>');
}
function md(text) {
  const lines = String(text || "").replace(/\r/g, "").split("\n");
  const splitRow = (l) => l.trim().replace(/^\|/, "").replace(/\|$/, "").split("|");
  let html = "", i = 0;
  while (i < lines.length) {
    const l = lines[i];
    if (/^\s*\|/.test(l) && i + 1 < lines.length && /^\s*\|?\s*:?-{2,}/.test(lines[i + 1])) {
      const head = splitRow(l); i += 2; let rows = "";
      while (i < lines.length && /^\s*\|/.test(lines[i])) rows += "<tr>" + splitRow(lines[i++]).map((c) => `<td>${mdInline(c.trim())}</td>`).join("") + "</tr>";
      html += `<div class="md-table"><table><thead><tr>${head.map((h) => `<th>${mdInline(h.trim())}</th>`).join("")}</tr></thead><tbody>${rows}</tbody></table></div>`;
    } else if (/^#{1,4}\s/.test(l)) { html += `<h4>${mdInline(l.replace(/^#+\s*/, ""))}</h4>`; i++; }
    else if (/^\s*[-*]\s+/.test(l)) {
      html += "<ul>"; while (i < lines.length && /^\s*[-*]\s+/.test(lines[i])) html += `<li>${mdInline(lines[i++].replace(/^\s*[-*]\s+/, ""))}</li>`; html += "</ul>";
    } else if (/^\s*\d+[.)]\s+/.test(l)) {
      html += "<ol>"; while (i < lines.length && /^\s*\d+[.)]\s+/.test(lines[i])) html += `<li>${mdInline(lines[i++].replace(/^\s*\d+[.)]\s+/, ""))}</li>`; html += "</ol>";
    } else if (!l.trim()) { i++; }
    else {
      const p = [];
      while (i < lines.length && lines[i].trim() && !/^\s*(\||#{1,4}\s|[-*]\s+|\d+[.)]\s+)/.test(lines[i])) p.push(mdInline(lines[i++]));
      html += `<p>${p.join("<br>")}</p>`;
    }
  }
  return html;
}

function humanizeAudit(e) {
  const items = (e.items || []).map((i) => i.itemId).join(", ");
  switch (e.event) {
    case "decision_executed": {
      const a = ACTION[e.action] || { past: e.action };
      const to = e.result?.newStage || e.result?.newWorkflowState || e.result?.error || "";
      return { kind: "decision", title: `${a.past} ${e.itemId}`, detail: `${e.status === "done" ? "Now: " + to : "Failed: " + to}. Signed by ${e.user}. Copilot had recommended "${recInfo(e.agentRecommendation).label}".` };
    }
    case "confirmation_requested": return { kind: "request", title: `Sign-off requested`, detail: `${items} - prepared by ${e.requestedBy}` };
    case "confirmation_cancelled": return { kind: "cancel", title: "Sign-off cancelled", detail: "Nothing was executed." };
    case "recommendation": return { kind: "ai", title: `Copilot assessed ${e.itemId}`, detail: `${recInfo(e.recommendation).label} - ${e.summary?.PASS ?? 0} passed, ${e.summary?.FAIL ?? 0} failed, ${e.summary?.WARN ?? 0} warnings` };
    case "chat_turn": return { kind: "chat", title: `Asked Copilot${e.channel === "teams" ? " in Teams" : ""}`, detail: `"${e.prompt}" - ${(e.latencyMs / 1000).toFixed(1)}s on ${e.model}` };
    case "voice_session_started": return { kind: "chat", title: "Teams voice session started", detail: `${e.model} \u00b7 voice ${e.voice} \u00b7 ${e.tools?.length || 0} tools` };
    case "voice_error": return { kind: "cancel", title: "Voice error", detail: e.detail };
    case "tool_call": return { kind: "tool", title: `Tool: ${e.tool}`, detail: `${e.readWrite === "HITL" ? "Human sign-off gate" : "Read-only"}${e.ok ? "" : " - error"}` };
    case "demo_reset": return { kind: "system", title: "Demo data reset", detail: `As of ${e.asOf}` };
    case "chat_error": return { kind: "cancel", title: "Copilot error", detail: e.detail };
    case "rules_changed": {
      const what = { update_rule: `Rule ${e.ruleId} changed`, create_custom_rule: `Rule ${e.ruleId} created`, update_custom_rule: `Rule ${e.ruleId} changed`,
        delete_custom_rule: `Rule ${e.ruleId} deleted`, update_requirements: "CTSO checklist changed", update_thresholds: "Thresholds changed",
        restore_defaults: "Rule set restored to defaults" }[e.action] || "Rule set changed";
      const after = Array.isArray(e.after) ? e.after.join(", ") : e.after?.conditions ? e.after.title
        : e.after ? Object.entries(e.after).map(([k, v]) => `${k}: ${Array.isArray(v) ? v.join(" / ") : v}`).join(", ") : "";
      return { kind: "system", title: what, detail: `${after ? after + " \u00b7 " : ""}by ${e.user} \u00b7 version ${e.version}` };
    }
    case "admin_granted": return { kind: "system", title: "Rule editing unlocked", detail: "Admin key accepted" };
    case "admin_denied": return { kind: "cancel", title: "Rule editing refused", detail: e.reason };
    default: return { kind: "system", title: e.event, detail: "" };
  }
}

function sessionKey(name) {
  let id = sessionStorage.getItem(name);
  if (!id) { id = crypto.randomUUID(); sessionStorage.setItem(name, id); }
  return id;
}
