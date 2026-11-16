"use strict";
// Rules tab: view and administer the rule set (built-in checks, custom no-code rules, CTSO checklist, thresholds).

const RULES = (() => {
  const R = { cfg: null, tab: "invoice", draftReqs: null, showRemoved: false };
  const SEV = { blocking: { label: "Blocking", tone: "bad" }, review: { label: "Review", tone: "warn" }, advisory: { label: "Advisory", tone: "neutral" } };
  const view = () => $("#rulesView");
  const locked = () => !R.cfg?.canEdit;
  const dis = () => (locked() ? "disabled" : "");

  async function render() {
    try {
      R.cfg = await api("/api/admin/rules");
    } catch (e) { toast(e.message, true); return; }
    R.draftReqs = null;
    draw();
  }

  async function save(path, method, body, msg) {
    try {
      R.cfg = await api(path, { method, body: body ? JSON.stringify(body) : undefined });
      R.draftReqs = null;
      $("#modal").classList.remove("show");
      draw();
      toast(msg);
      if (typeof refresh === "function") refresh().then(() => { if (!view().hidden && !R.draftReqs) draw(); }).catch(() => {});
      return true;
    } catch (e) {
      if (/Unlock editing/.test(e.message)) { R.cfg.canEdit = false; draw(); }
      toast(e.message, true);
      return false;
    }
  }

  // ---------------------------------------------------------------- layout
  function rulesFor(system) {
    const prefix = system === "invoice" ? "I" : "M";
    const builtin = Object.entries(R.cfg.rules).filter(([id]) => id.startsWith(prefix)).map(([id, r]) => ({ id, ...r, builtin: true }));
    const custom = R.cfg.custom.filter((r) => r.system === system).map((r) => ({ ...r, builtin: false }));
    return [...builtin, ...custom];
  }

  function draw() {
    const c = R.cfg;
    const inv = rulesFor("invoice").filter((r) => !r.removed), memo = rulesFor("memo").filter((r) => !r.removed);
    const when = c.updatedAt ? new Date(c.updatedAt).toLocaleString("en-GB", { day: "numeric", month: "short", hour: "2-digit", minute: "2-digit" }) : null;
    view().innerHTML = `
      <section class="rules-hero">
        <div>
          <div class="eyebrow">Policy administration</div>
          <h1>Rule set</h1>
          <p>Copilot reviews every memo and invoice against these rules. Built-in checks run in code; you control their wording,
             severity and whether they apply. Add your own no-code rules, map the CTSO checklist and set thresholds.
             Changes apply to the whole queue immediately and are recorded in the audit trail.</p>
          <div class="rules-meta">${when ? `Version ${c.version} \u00b7 changed ${esc(when)} by ${esc(c.updatedBy)}` : "Bank defaults \u00b7 not changed yet"}</div>
        </div>
        <div class="rules-hero-actions">
          ${locked()
            ? (c.adminByRole ? `<span class="pill neutral">${icon("lock")}View only</span>` : `<button class="btn primary" id="rUnlock">${icon("lock")}Unlock editing</button>`)
            : `<span class="pill good">${icon("unlock")}Editing enabled</span>${c.adminConfigured ? `<button class="btn glass" id="rLock">Lock</button>` : ""}`}
          <button class="btn glass" id="rRestore" ${dis()}>${icon("refresh")}Restore defaults</button>
        </div>
      </section>
      <section class="panel rules-panel">
        <div class="panel-head">
          <div class="segmented" id="rTabs">
            ${[["invoice", "Invoice rules", inv.length], ["memo", "Memo rules", memo.length], ["checklist", "CTSO checklist", c.requirements.length], ["params", "Thresholds", null]]
              .map(([id, label, n]) => `<button data-tab="${id}" class="${R.tab === id ? "active" : ""}">${label}${n != null ? `<span class="count">${n}</span>` : ""}</button>`).join("")}
          </div>
          ${["invoice", "memo"].includes(R.tab) ? `<button class="btn primary" id="rNew" ${dis()}>${icon("plus")}New rule</button>` : ""}
        </div>
        ${locked() ? `<div class="rules-locked">${icon("lock")}<span>View only. ${c.adminByRole ? "Rule changes need membership of the rules administrators security group." : c.adminConfigured ? "Unlock editing with the admin key to change rules." : "Editing is disabled because no admin key is configured."}</span></div>` : ""}
        <div class="rules-body">${R.tab === "checklist" ? checklistHtml() : R.tab === "params" ? paramsHtml() : tableHtml(R.tab)}</div>
      </section>`;
    wire();
  }

  function queueHits(id) {
    return (typeof S !== "undefined" ? S.items : []).filter((i) => i.flags.includes(id)).length;
  }

  function condText(system, conds, match) {
    const f = R.cfg.fields[system];
    return conds.map((c) => `${f[c.field]?.label || c.field} ${c.op}${["is empty", "is not empty"].includes(c.op) ? "" :
      ` ${typeof c.value === "number" ? c.value.toLocaleString("en-US") : c.value}`}`).join(match === "any" ? " or " : " and ");
  }

  function tableHtml(system) {
    const all = rulesFor(system);
    const active = all.filter((r) => !r.removed), removed = all.filter((r) => r.removed);
    const row = (r) => {
      const hits = queueHits(r.id);
      const sub = r.builtin
        ? `${esc(R.cfg.builtinTypes[r.id])}${r.short ? ` \u00b7 flag: \u201c${esc(r.short)}\u201d` : ""}`
        : `When ${esc(condText(system, r.conditions, r.match))}`;
      return `<tr class="${r.enabled ? "" : "off"}" data-id="${esc(r.id)}">
        <td class="r-id">${esc(r.id)}</td>
        <td><div class="r-title">${esc(r.title)} ${r.builtin ? "" : `<span class="pill accent">Custom</span>`}</div><div class="r-sub">${sub}</div></td>
        <td class="r-src">${esc(r.citation || "")}</td>
        <td><select class="r-sev sev-${r.severity}" data-act="severity" ${dis()} aria-label="Severity of ${esc(r.id)}">
          ${Object.entries(SEV).map(([k, v]) => `<option value="${k}" ${k === r.severity ? "selected" : ""}>${v.label}</option>`).join("")}</select></td>
        <td class="r-hits">${hits ? `<span class="pill warn">${hits} in queue</span>` : `<span class="muted small">\u2013</span>`}</td>
        <td><label class="switch" title="${r.enabled ? "Active" : "Off"}"><input type="checkbox" data-act="toggle" ${r.enabled ? "checked" : ""} ${dis()}><span></span></label></td>
        <td class="r-actions">
          <button class="btn text" data-act="edit" ${dis()}>${icon("edit")}Edit</button>
          <button class="btn text danger" data-act="${r.builtin ? "remove" : "delete"}" ${dis()}>${icon("trash")}${r.builtin ? "Remove" : "Delete"}</button>
        </td></tr>`;
    };
    return `<table class="rules-table">
      <thead><tr><th>ID</th><th>Rule</th><th>Source</th><th>Severity</th><th>Queue</th><th>Active</th><th></th></tr></thead>
      <tbody>${active.map(row).join("")}</tbody></table>
      <div class="sev-legend">${Object.entries(R.cfg.severities).map(([k, v]) => `<span><i class="sev-dot sev-${k}"></i>${esc(v)}</span>`).join("")}</div>
      ${removed.length ? `<div class="removed">
        <button class="btn text" id="rShowRemoved">${icon("chevron")}${removed.length} removed rule${removed.length > 1 ? "s" : ""}</button>
        ${R.showRemoved ? `<ul>${removed.map((r) => `<li data-id="${esc(r.id)}"><span><strong>${esc(r.id)}</strong> ${esc(r.title)}</span>
          <button class="btn outline" data-act="restore" ${dis()}>Restore</button></li>`).join("")}</ul>` : ""}</div>` : ""}`;
  }

  function invoiceRuleOptions() {
    return rulesFor("invoice").filter((r) => !r.removed);
  }

  function checklistHtml() {
    const reqs = R.draftReqs || R.cfg.requirements;
    const opts = invoiceRuleOptions();
    return `<p class="muted small rules-intro">Each requirement on the CTSO invoice checklist rolls up from the rules mapped to it:
        a blocking failure fails the requirement; a review or advisory finding marks it for attention.</p>
      <div class="req-list">${reqs.map((q, i) => `<div class="req-card" data-i="${i}">
        <div class="req-top"><span class="req-id">${esc(q.id)}</span>
          <input class="r-input" data-k="title" value="${esc(q.title)}" maxlength="80" ${dis()} aria-label="Requirement title">
          <button class="icon-btn subtle" data-act="req-del" title="Delete requirement" ${dis()}>${icon("trash")}</button></div>
        <textarea class="r-input" data-k="requirement" rows="2" maxlength="300" ${dis()} aria-label="Requirement text">${esc(q.requirement)}</textarea>
        <div class="req-checks">${opts.map((r) => `<button class="chip ${q.checks.includes(r.id) ? "on" : ""}" data-act="req-chk" data-id="${esc(r.id)}"
          title="${esc(r.title)}" ${dis()}>${esc(r.id)}${r.builtin ? "" : " \u2605"}</button>`).join("")}</div></div>`).join("")}</div>
      <div class="rules-foot">
        <button class="btn outline" id="rReqAdd" ${dis()}>${icon("plus")}Add requirement</button>
        <span class="spacer"></span>
        ${R.draftReqs ? `<button class="btn outline" id="rReqDiscard">Discard</button>` : ""}
        <button class="btn primary" id="rReqSave" ${R.draftReqs && !locked() ? "" : "disabled"}>Save checklist</button>
      </div>`;
  }

  function paramsHtml() {
    const p = R.cfg.params;
    const num = (k, label, help) => `<label class="r-field"><span>${label}</span>
      <div class="r-aed"><em>AED</em><input type="number" min="1" step="1000" data-p="${k}" value="${p[k]}" ${dis()}></div><small>${help}</small></label>`;
    return `<div class="params-grid">
        ${num("invoiceCtsoMinAed", "CTSO approval from", "Invoices at or above this amount route through HOIT and CTSO; smaller invoices reaching CTSO are flagged (I08).")}
        ${num("cfoAboveAed", "CFO approval from", "Invoices at or above this amount need HOFC and CFO after CTSO; memos above it need the CFO (M01).")}
        ${num("ceoAboveAed", "CEO approval from", "Invoices at or above this amount, and memos above it, also need the CEO.")}
        <label class="r-field"><span>CTSO SLA</span><div class="r-aed"><input type="number" min="1" max="10" data-p="slaWorkingDays" value="${p.slaWorkingDays}" ${dis()}><em>working days</em></div>
          <small>Items past this at your gate are flagged overdue (I11) and counted in the KPIs.</small></label>
        <label class="r-field wide"><span>May authorise invoices without a PO</span>
          <input class="r-input" data-p="noPoApprovers" value="${esc(p.noPoApprovers.join(", "))}" maxlength="300" ${dis()}>
          <small>Comma-separated roles. The no-PO email authorisation must come from one of them (I01).</small></label>
      </div>
      <div class="rules-foot"><span class="spacer"></span><button class="btn primary" id="rParamsSave" ${dis()}>Save thresholds</button></div>`;
  }

  // ---------------------------------------------------------------- events
  function wire() {
    const v = view();
    $("#rUnlock")?.addEventListener("click", unlockModal);
    $("#rLock")?.addEventListener("click", async () => { await fetch("/api/admin/logout", { method: "POST" }); render(); });
    $("#rRestore")?.addEventListener("click", () => confirmModal("Restore the bank defaults?",
      "All rule settings, custom rules, the CTSO checklist and thresholds return to the defaults. Custom rules are deleted.",
      "Restore defaults", () => save("/api/admin/restore-defaults", "POST", null, "Bank defaults restored.")));
    $$("#rTabs button", v).forEach((b) => (b.onclick = () => { R.tab = b.dataset.tab; draw(); }));
    $("#rNew")?.addEventListener("click", () => customModal(R.tab));
    $("#rShowRemoved")?.addEventListener("click", () => { R.showRemoved = !R.showRemoved; draw(); });

    $$(".rules-table tr[data-id], .removed li[data-id]", v).forEach((tr) => {
      const id = tr.dataset.id;
      const custom = R.cfg.custom.find((r) => r.id === id);
      const builtin = R.cfg.rules[id];
      tr.querySelectorAll("[data-act]").forEach((el) => {
        const act = el.dataset.act;
        const ev = act === "severity" || act === "toggle" ? "change" : "click";
        el.addEventListener(ev, () => {
          if (act === "severity") return patch(id, custom, { severity: el.value }, `${id} is now ${SEV[el.value].label.toLowerCase()}.`);
          if (act === "toggle") return patch(id, custom, { enabled: el.checked }, `${id} ${el.checked ? "switched on" : "switched off"}.`);
          if (act === "edit") return custom ? customModal(custom.system, custom) : builtinModal(id, builtin);
          if (act === "restore") return save(`/api/admin/rules/${id}`, "PUT", { removed: false }, `${id} restored.`);
          if (act === "remove") return confirmModal(`Remove ${id}?`, `\u201c${builtin.title}\u201d stops running and leaves the CTSO checklist mapping. You can restore it later.`,
            "Remove rule", () => save(`/api/admin/rules/${id}`, "PUT", { removed: true }, `${id} removed.`));
          if (act === "delete") return confirmModal(`Delete ${id}?`, `\u201c${custom.title}\u201d is deleted permanently.`,
            "Delete rule", () => save(`/api/admin/custom-rules/${id}`, "DELETE", null, `${id} deleted.`));
        });
      });
    });

    $$(".req-card", v).forEach((card) => {
      const i = +card.dataset.i;
      const draft = () => (R.draftReqs ||= structuredClone(R.cfg.requirements));
      card.querySelectorAll(".r-input").forEach((el) => el.addEventListener("input", () => {
        draft()[i][el.dataset.k] = el.value;
        const saveBtn = $("#rReqSave");
        if (saveBtn.disabled) { saveBtn.disabled = false; }
      }));
      card.querySelector("[data-act=req-del]").onclick = () => { draft().splice(i, 1); draw(); };
      card.querySelectorAll("[data-act=req-chk]").forEach((b) => (b.onclick = () => {
        const q = draft()[i];
        q.checks = q.checks.includes(b.dataset.id) ? q.checks.filter((x) => x !== b.dataset.id) : [...q.checks, b.dataset.id];
        draw();
      }));
    });
    $("#rReqAdd")?.addEventListener("click", () => {
      const reqs = (R.draftReqs ||= structuredClone(R.cfg.requirements));
      const n = Math.max(0, ...reqs.map((q) => +(q.id.match(/\d+$/)?.[0] || 0))) + 1;
      reqs.push({ id: `R${n}`, title: "New requirement", requirement: "Describe what must be true before CTSO approval", checks: [] });
      draw();
    });
    $("#rReqDiscard")?.addEventListener("click", () => { R.draftReqs = null; draw(); });
    $("#rReqSave")?.addEventListener("click", () => {
      const empty = R.draftReqs.find((q) => !q.checks.length);
      if (empty) { toast(`${empty.id} needs at least one rule mapped to it.`, true); return; }
      save("/api/admin/requirements", "PUT", { requirements: R.draftReqs }, "CTSO checklist saved.");
    });
    $("#rParamsSave")?.addEventListener("click", () => {
      const val = (k) => $(`[data-p=${k}]`, v).value;
      save("/api/admin/params", "PUT", {
        invoiceCtsoMinAed: +val("invoiceCtsoMinAed"), cfoAboveAed: +val("cfoAboveAed"), ceoAboveAed: +val("ceoAboveAed"),
        slaWorkingDays: +val("slaWorkingDays"), noPoApprovers: val("noPoApprovers").split(",").map((s) => s.trim()).filter(Boolean),
      }, "Thresholds saved.");
    });
  }

  function patch(id, custom, change, msg) {
    if (!custom) return save(`/api/admin/rules/${id}`, "PUT", change, msg);
    const { id: _id, ...body } = { ...custom, ...change };
    return save(`/api/admin/custom-rules/${id}`, "PUT", body, msg);
  }

  // ---------------------------------------------------------------- modals
  function modal(title, sub, body, okLabel, okTone = "primary") {
    $("#modal").innerHTML = `<div class="modal ${body.length > 1500 ? "wide" : ""}" role="dialog" aria-modal="true">
      <div class="modal-head"><div class="muted small">${esc(sub)}</div><h3>${esc(title)}</h3></div>
      <div class="modal-body">${body}</div>
      <div class="modal-foot"><button class="btn outline" id="mCancel">Cancel</button><button class="btn ${okTone}" id="mOk">${esc(okLabel)}</button></div></div>`;
    $("#modal").classList.add("show");
    $("#mCancel").onclick = () => $("#modal").classList.remove("show");
    return $("#mOk");
  }

  function confirmModal(title, text, okLabel, onOk) {
    modal(title, "Rule administration", `<p class="r-confirm">${esc(text)}</p>`, okLabel, "bad").onclick = onOk;
  }

  function unlockModal() {
    const ok = modal("Unlock editing", "Rule administration",
      `<label class="r-field"><span>Admin key</span><input type="password" class="r-input" id="rKey" autocomplete="off" maxlength="200"></label>
       <p class="muted small">Editing stays unlocked in this browser for two hours. Every change is audited.</p>`, "Unlock");
    const key = $("#rKey");
    key.focus();
    key.addEventListener("keydown", (e) => { if (e.key === "Enter") ok.click(); });
    ok.onclick = async () => {
      try {
        await api("/api/admin/login", { method: "POST", body: JSON.stringify({ key: key.value }) });
        $("#modal").classList.remove("show");
        toast("Editing unlocked.");
        render();
      } catch (e) { toast(e.message, true); }
    };
  }

  const sevSelect = (cur) => `<select class="r-input" id="rSev">${Object.entries(R.cfg.severities)
    .map(([k, v]) => `<option value="${k}" ${k === cur ? "selected" : ""}>${esc(v)}</option>`).join("")}</select>`;

  function builtinModal(id, r) {
    const d = R.cfg.defaults[id];
    const ok = modal(`Edit ${id}`, `Built-in rule \u00b7 ${R.cfg.builtinTypes[id]}`, `
      <label class="r-field"><span>Rule</span><input class="r-input" id="rTitle" maxlength="160" value="${esc(r.title)}"></label>
      <label class="r-field"><span>Flag label <small>shown on the queue and in the brief when it fails</small></span>
        <input class="r-input" id="rShort" maxlength="80" value="${esc(r.short)}"></label>
      <label class="r-field"><span>Source</span><input class="r-input" id="rCite" maxlength="120" value="${esc(r.citation)}"></label>
      <label class="r-field"><span>Severity</span>${sevSelect(r.severity)}</label>
      <p class="muted small">The check logic is maintained in code. Default wording: \u201c${esc(d.title)}\u201d (${esc(d.citation)}).</p>`, "Save");
    ok.onclick = () => save(`/api/admin/rules/${id}`, "PUT", {
      title: $("#rTitle").value.trim(), short: $("#rShort").value.trim(), citation: $("#rCite").value.trim(), severity: $("#rSev").value,
    }, `${id} updated.`);
  }

  function customModal(system, rule) {
    const fields = R.cfg.fields[system];
    const r = rule || { title: "", short: "", message: "", citation: "", severity: "review", enabled: true, match: "all",
      conditions: [{ field: "amountAed", op: ">", value: "" }] };
    let conds = structuredClone(r.conditions);
    const ok = modal(rule ? `Edit ${rule.id}` : `New ${system} rule`, "Custom rule \u00b7 no code", `
      <label class="r-field"><span>Rule</span><input class="r-input" id="rTitle" maxlength="160" value="${esc(r.title)}" placeholder="e.g. Invoices above AED 250K need CFO pre-review"></label>
      <div class="r-cond-head"><span>Flag the item when</span>
        <select class="r-input" id="rMatch"><option value="all" ${r.match === "all" ? "selected" : ""}>all conditions match</option>
          <option value="any" ${r.match === "any" ? "selected" : ""}>any condition matches</option></select></div>
      <div id="rConds"></div>
      <button class="btn text" id="rAddCond">${icon("plus")}Add condition</button>
      <label class="r-field"><span>Flag label <small>short, shown on the queue</small></span><input class="r-input" id="rShort" maxlength="80" value="${esc(r.short)}" placeholder="e.g. Above AED 250K - CFO pre-review"></label>
      <label class="r-field"><span>Action for the submitter <small>goes into the decision note</small></span>
        <textarea class="r-input" id="rMsg" rows="2" maxlength="400">${esc(r.message)}</textarea></label>
      <div class="r-two">
        <label class="r-field"><span>Source</span><input class="r-input" id="rCite" maxlength="120" value="${esc(r.citation)}" placeholder="Bank policy (custom rule)"></label>
        <label class="r-field"><span>Severity</span>${sevSelect(r.severity)}</label>
      </div>`, rule ? "Save rule" : "Create rule");
    $(".modal").classList.add("wide");

    const drawConds = () => {
      $("#rConds").innerHTML = conds.map((c, i) => {
        const kind = fields[c.field]?.kind || "number";
        const ops = R.cfg.ops[kind];
        const noVal = ["is empty", "is not empty"].includes(c.op);
        const valInput = kind === "bool"
          ? `<select class="r-input" data-k="value"><option value="true" ${c.value === true || c.value === "true" ? "selected" : ""}>Yes</option><option value="false" ${c.value === false || c.value === "false" ? "selected" : ""}>No</option></select>`
          : `<input class="r-input" data-k="value" ${kind === "number" ? `type="number"` : ""} maxlength="120" value="${esc(c.value ?? "")}" ${noVal ? "disabled" : ""}>`;
        return `<div class="r-cond" data-i="${i}">
          <select class="r-input" data-k="field">${Object.entries(fields).map(([k, f]) => `<option value="${k}" ${k === c.field ? "selected" : ""}>${esc(f.label)}</option>`).join("")}</select>
          <select class="r-input" data-k="op">${ops.map((o) => `<option ${o === c.op ? "selected" : ""}>${esc(o)}</option>`).join("")}</select>
          ${valInput}
          <button class="icon-btn subtle" data-k="del" title="Remove condition" ${conds.length === 1 ? "disabled" : ""}>${icon("x")}</button></div>`;
      }).join("");
      $$("#rConds .r-cond").forEach((row) => {
        const i = +row.dataset.i;
        row.querySelectorAll("[data-k]").forEach((el) => {
          if (el.dataset.k === "del") { el.onclick = () => { conds.splice(i, 1); drawConds(); }; return; }
          el.onchange = el.oninput = () => {
            conds[i][el.dataset.k] = el.value;
            if (el.dataset.k === "field") {
              const kind = fields[el.value].kind;
              if (!R.cfg.ops[kind].includes(conds[i].op)) conds[i].op = R.cfg.ops[kind][0];
              conds[i].value = kind === "bool" ? "true" : "";
              drawConds();
            } else if (el.dataset.k === "op") drawConds();
          };
        });
      });
    };
    drawConds();
    $("#rAddCond").onclick = () => { if (conds.length < 5) { conds.push({ field: Object.keys(fields)[0], op: ">", value: "" }); drawConds(); } };

    ok.onclick = () => {
      const body = {
        system, title: $("#rTitle").value.trim(), short: $("#rShort").value.trim(), message: $("#rMsg").value.trim(),
        citation: $("#rCite").value.trim(), severity: $("#rSev").value, enabled: r.enabled, match: $("#rMatch").value,
        conditions: conds.map((c) => {
          const kind = fields[c.field].kind;
          const noVal = ["is empty", "is not empty"].includes(c.op);
          return { field: c.field, op: c.op, value: noVal ? null : kind === "number" && c.value !== "" ? Number(c.value) : kind === "bool" ? String(c.value) === "true" : c.value };
        }),
      };
      if (body.title.length < 3) { toast("Give the rule a name.", true); return; }
      save(rule ? `/api/admin/custom-rules/${rule.id}` : "/api/admin/custom-rules", rule ? "PUT" : "POST", body,
        rule ? `${rule.id} updated.` : "Rule created and applied to the queue.");
    };
  }

  return { render };
})();
