"use strict";

/* ------------------------------------------------------------------ case view */
const STAGES = ["Reading and analysing your source", "Designing the decision dilemma", "Writing the case narrative", "Building stakeholder views and exhibits", "Writing the teaching note", "Running quality checks"];

// A question with two honest answers. The shared dialog when it is there, the browser's own box otherwise.
async function confirmDialog({ title, message, confirmLabel, cancelLabel = "Cancel", danger = false }) {
  const u = ui();
  if (u?.confirm) return !!(await u.confirm({ title, body: message, confirmLabel, cancelLabel, danger }));
  return typeof confirm === "function" ? confirm(message) : false;
}
// Edits live only in the page until they are saved: ask before anything replaces them. Resolves true when it is safe to go on.
async function leaveEdits(message = "You have changes that are not saved. Leave without saving them?") {
  if (!unsaved()) { state.editing = false; return true; }
  const ok = await confirmDialog({ title: "Discard your edits?", message, confirmLabel: "Discard edits", cancelLabel: "Keep editing", danger: true });
  if (ok) state.editing = false;
  return ok;
}

const callout = (kind, html, role = "") => `<div class="callout ${kind}"${role ? ` role="${role}"` : ""}>${icon({ info: "info", warn: "alert-triangle", danger: "alert-circle", success: "check-circle" }[kind] || "info")}<div>${html}</div></div>`;
const crumbTrail = (items) => `<nav aria-label="Breadcrumb" class="no-print"><ol class="crumbs">${items.map(([label, href]) => `<li>${href ? `<a href="${esc(href)}">${esc(label)}</a>` : `<span aria-current="page">${esc(label)}</span>`}</li>`).join("")}</ol></nav>`;
const clock = (s) => { s = Math.max(0, Math.floor(s)); return s >= 60 ? `${Math.floor(s / 60)} min ${s % 60} s` : `${s} s`; };
const reduceMotion = () => typeof matchMedia === "function" && matchMedia("(prefers-reduced-motion: reduce)").matches;

// Claim chips: how a statement is backed. Always an icon and a word, never colour alone (also used by Case Arena feedback).
const CLAIMS = { evidence: ["check-circle", "Evidence", "stated in the source"], inference: ["arrow-right", "Inference", "reasoned from the evidence"], assumption: ["flag", "Assumption", "added to make the case teachable"], unsupported: ["alert-triangle", "Unsupported", "no backing found"] };
const claimChip = (type, label) => { const [ic, name] = CLAIMS[type] || CLAIMS.unsupported; return `<span class="claim claim-${CLAIMS[type] ? type : "unsupported"}">${icon(ic, "sm")}<span>${esc(label || name)}</span></span>`; };
const claimLegend = () => `<p class="claim-legend small muted">${Object.keys(CLAIMS).map((k) => `${claimChip(k)} ${CLAIMS[k][2]}`).join(" &middot; ")}</p>`;

async function viewCase(id, tab) {
  const nav = state.nav;
  app.innerHTML = `<div class="case-page" aria-busy="true"><span class="sr-only" role="status">Loading the case</span><div class="skeleton title"></div><div class="skeleton short"></div><div class="skeleton block"></div></div>`;
  await loadStatus();
  const c = await api("/api/cases/" + id);
  if (nav !== state.nav) return;
  stopPoll();
  if (c.status === "queued" || c.status === "running") return drawProgress(c);
  if (c.status === "failed") return drawFailed(c);
  drawCase(c, TABS.some(([k]) => k === tab) ? tab : "case");
}

function drawProgress(c) {
  const idx = STAGES.indexOf(c.stage), pct = Math.max(0, Math.min(100, Number(c.progress) || 0));
  const stage = c.stage || (c.status === "queued" ? "Waiting for a free slot" : "Starting");
  app.innerHTML = `<div class="case-page gen">
    ${crumbTrail([["My cases", "#/cases"], [c.title]])}
    <header class="case-top"><h1>Writing your case</h1><p class="case-sub">${esc(c.title)}</p></header>
    <section class="card gen-card" aria-labelledby="genStage">
      <h2 id="genStage" class="gen-stage"><span class="spinner dark" aria-hidden="true"></span> ${esc(stage)}</h2>
      <div class="progress" role="progressbar" aria-label="Case progress" aria-valuemin="0" aria-valuemax="100" aria-valuenow="${pct}"><div style="width:${pct}%"></div></div>
      <p class="gen-meta"><b>${pct}%</b> done<span id="genElapsed"></span> &middot; usually 3 to 8 minutes, longer if an AI service is busy</p>
      ${c.notice ? callout("warn", esc(localTimes(c.notice)), "status") : ""}
      <ol class="stage-list">${STAGES.map((s, i) => { const done = idx > i || pct === 100, now = !done && idx === i; return `<li class="${done ? "done" : now ? "now" : ""}"><span>${s}</span><span class="st-state">${done ? "Done" : now ? "In progress" : "Waiting"}</span></li>`; }).join("")}</ol>
      ${(c.materials || []).length ? `<p class="muted small">After the case: ${c.materials.map(materialLabel).join(", ")}.</p>` : ""}
    </section>
    ${callout("info", `<b>You can leave this page.</b> The case will appear in My cases, and you will get an Inbox message${state.status.email ? " and an email" : ""} when it is ready.`)}
  </div>`;
  if (state.genStage !== c.stage) { state.genStage = c.stage; announce(`${stage}, ${pct} percent`); }
  tickElapsed(c, state.nav);
  pollProgress(c, state.nav);
}

// Elapsed time counts up each second without asking the server. Stops when the page is left or redrawn.
function tickElapsed(c, nav) {
  clearTimeout(state.tick);
  const since = Number(c.created_at);
  if (!since) return;
  const paint = () => { const el = $("#genElapsed"); if (el) el.textContent = ` · ${clock(Date.now() / 1000 - since)} elapsed`; return !!el; };
  paint();
  const loop = () => { state.tick = setTimeout(() => { if (nav === state.nav && paint()) loop(); }, 1000); };
  loop();
}

function pollProgress(c, nav) {
  schedulePoll(async () => {
    const n = await api("/api/cases/" + c.id).catch(() => null);
    if (nav !== state.nav) return;
    if (!n) return pollProgress(c, nav);
    if (n.status === "ready" || n.status === "failed") {
      clearTimeout(state.tick);
      if (n.status === "ready") { drawCase(n); toast("Your case is ready!"); } else drawFailed(n);
    } else if (n.stage !== c.stage || n.progress !== c.progress || n.notice !== c.notice) drawProgress(n);
    else pollProgress(c, nav);
  }, 3000);
}

// What went wrong, in words a teacher can act on. The original message stays available underneath.
function plainReason(err) { return friendlyError(err); }

function drawFailed(c) {
  app.innerHTML = `<div class="case-page gen">
    ${crumbTrail([["My cases", "#/cases"], [c.title]])}
    <header class="case-top"><h1>We couldn't finish this case</h1><p class="case-sub">${esc(c.title)}</p></header>
    <section class="card">
      ${callout("danger", `<b>${esc(plainReason(c.error))}</b> Your source is saved, so you have not lost any work.`)}
      ${c.notice ? callout("warn", esc(localTimes(c.notice)), "status") : ""}
      <h2>What you can do</h2>
      <ol class="steps-list"><li><b>Try again.</b> This often works the second time.</li>
        <li><b>Use a different source.</b> If a web link keeps failing, save the page as a PDF and upload that instead.</li>
        <li><b>Ask your administrator</b> if it keeps failing. Give them the details below.</li></ol>
      <details><summary>Details for your administrator</summary><p class="small">${esc(c.error || "No further details were recorded.")}</p></details>
      ${aiNotice()}
      <div class="actions"><button class="btn" id="retry">${icon("refresh")} Try again</button><a class="btn ghost" href="#/new">Use a different source</a><button class="btn quiet danger" id="del">${icon("trash")} Delete this case</button></div>
    </section></div>`;
  $("#retry").onclick = async () => {
    const b = $("#retry"); busy(b, true, "Starting…");
    try { await api(`/api/cases/${c.id}/retry`, { method: "POST" }); await viewCase(c.id); }
    catch (e) { toast(e.message, true); busy(b, false); }
  };
  $("#del").onclick = () => deleteCase(c);
}

const TABS = [["case", "Case"], ["exhibits", "Exhibits"], ["stakeholders", "Stakeholders"], ["tn", "Teaching note"], ["materials", "Study materials"], ["quality", "Quality check"], ["source", "Source"]];

// On a phone the row of tabs scrolls sideways: keep the current one in sight.
function showTab(el) { if (el?.parentElement) el.parentElement.scrollLeft = el.offsetLeft - el.parentElement.offsetLeft - 24; }

// A small menu button (Teach this case). Arrow keys move, Escape closes and gives focus back to the button.
function closeMenus(back = false) {
  $$(".menu-pop:not([hidden])").forEach((pop) => {
    pop.hidden = true;
    const btn = pop.previousElementSibling;
    btn.setAttribute("aria-expanded", "false");
    if (back) btn.focus();
  });
}
function wireMenu(btn, pop) {
  const items = () => $$('[role="menuitem"]', pop);
  const open = () => { closeMenus(); pop.hidden = false; btn.setAttribute("aria-expanded", "true"); items()[0]?.focus(); };
  btn.onclick = () => (pop.hidden ? open() : closeMenus(true));
  btn.onkeydown = (e) => { if (e.key === "ArrowDown" && pop.hidden) { e.preventDefault(); open(); } };
  pop.onkeydown = (e) => {
    const list = items(), at = list.indexOf(document.activeElement);
    const go = { ArrowDown: (at + 1) % list.length, ArrowUp: (at - 1 + list.length) % list.length, Home: 0, End: list.length - 1 }[e.key];
    if (go !== undefined) { e.preventDefault(); list[go].focus(); }
    else if (e.key === "Escape") { e.preventDefault(); e.stopPropagation(); closeMenus(true); }
    else if (e.key === "Tab") closeMenus();
  };
}
document.addEventListener("click", (e) => { if (!e.target.closest?.(".menu-wrap")) closeMenus(); });

function drawCase(c, tab = "case") {
  const p = c.package;
  state.case = c; state.pkg = p; state.editing = false; state.tab = tab;
  stopPoll(); // the materials tab starts its own
  clearTimeout(state.tick);
  const chips = Object.entries(c.context || {}).filter(([k, v]) => v && ["industry", "function", "role", "maturity", "geography", "audience"].includes(k)).map(([, v]) => `<span class="chip">${esc(v)}</span>`);
  app.innerHTML = `<div class="case-page" data-tab="${tab}">
    <header class="case-top no-print">
      ${crumbTrail([["My cases", "#/cases"], [c.title]])}
      <h1>${esc(c.title)}</h1>
      <div class="case-meta">
        <span class="status" data-status="ready">${icon("check-circle", "sm")}<span>Ready</span></span>
        ${c.share_url ? `<span class="chip shared">${icon("share", "sm")} Shared with students</span>` : ""}
        ${p.demo ? `<span class="chip sample">Sample (demo mode)</span>` : ""}${chips.join("")}
        ${c.updated_at ? `<span class="muted small">Updated ${esc(when(c.updated_at))}</span>` : ""}
      </div>
      <div class="case-actions">
        <div class="menu-wrap">
          <button class="btn" id="teach" aria-haspopup="menu" aria-expanded="false" aria-controls="teachMenu">${icon("trophy")} Teach this case ${icon("chevron-down", "sm")}</button>
          <div class="menu-pop" id="teachMenu" role="menu" aria-label="Teach this case" hidden>
            <a class="menu-item" role="menuitem" href="#/case/${c.id}/materials">${icon("layers")}<span><b>Study materials</b><small>Cards, role-play, classroom activities, infographic</small></span></a>
            <a class="menu-item" role="menuitem" href="#/case/${c.id}/arena">${icon("trophy")}<span><b>Run in Arena</b><small>A live game for your class</small></span></a>
            <a class="menu-item" role="menuitem" href="#/case/${c.id}/quiz">${icon("bar-chart")}<span><b>Run a live quiz</b><small>Quick questions on phones</small></span></a>
            <button class="menu-item" role="menuitem" id="share" type="button">${icon("share")}<span><b>Share with students</b><small>A link, no account needed</small></span></button>
            <button class="menu-item" role="menuitem" id="dl" type="button">${icon("download")}<span><b>Export</b><small>Word files, or save as PDF</small></span></button>
          </div>
        </div>
        <button class="btn ghost" id="edit" type="button">${icon("edit")} Edit</button>
        <button class="btn ghost" id="print" type="button">${icon("printer")} Print</button>
        <button class="btn quiet" id="more" type="button">${icon("clock")} History</button>
      </div>
    </header>
    ${(p.notices || []).length ? `<div class="case-notice no-print"><b>Please note:</b><ul>${p.notices.map((n) => `<li>${esc(n)}</li>`).join("")}</ul></div>` : ""}
    ${c.reviewed_at ? `<p class="small muted no-print draft-note">${icon("check-circle", "sm")} You marked this case as reviewed on ${esc(when(c.reviewed_at))}. <button class="linkbtn" id="unreview" type="button">Undo</button></p>`
      : `<div class="no-print draft-banner">${callout("warn", `<b>This is an AI-written draft.</b> Check the facts, figures and quotes before you teach or share it. <button class="btn small" id="markReviewed" type="button">${icon("check")} I have reviewed it</button>`)}</div>`}
    <div class="tabs no-print" role="group" aria-label="Parts of the case">${TABS.map(([k, l]) => `<button type="button" data-t="${k}" class="${k === tab ? "on" : ""}"${k === tab ? ` aria-current="true"` : ""}>${l}</button>`).join("")}</div>
    <div class="case-layout">
      <aside class="outline no-print" id="outlineBox" aria-label="On this page" hidden><p class="outline-title">On this page</p><ol id="outline"></ol></aside>
      <div class="case-main">
        <div id="editbar" class="editbar no-print" role="region" aria-label="Editing" hidden>
          <p class="editbar-msg">${icon("edit")}<span><b>Editing.</b> <span id="editState" aria-live="polite">Click any highlighted text to change it. Nothing is saved until you press Save changes.${c.share_url ? " The student link is on, so students see saved changes straight away." : ""}</span></span></p>
          <div class="editbar-actions"><button class="btn small" id="save" type="button">${icon("check")} Save changes</button><button class="btn ghost small" id="cancel" type="button">Discard</button></div>
        </div>
        <div id="pane"></div>
      </div>
    </div>
  </div>`;
  $$(".tabs button").forEach((b) => (b.onclick = async () => {
    if (!(await leaveEdits())) return;
    history.replaceState(null, "", `#/case/${c.id}/${b.dataset.t}`); // a refresh stays on this tab
    state.hash = location.hash;
    drawCase(state.case, b.dataset.t);
  }));
  showTab($(".tabs button.on"));
  wireMenu($("#teach"), $("#teachMenu"));
  $("#edit").onclick = () => setEditing(true);
  $("#cancel").onclick = async () => { if (await leaveEdits("Your changes are not saved and will be lost.")) { drawCase(state.case, tab); announce("Edits discarded."); } };
  $("#save").onclick = saveEdits;
  $("#share").onclick = () => { closeMenus(true); shareDialog(); };
  $("#dl").onclick = () => { closeMenus(true); downloadDialog(); };
  $("#print").onclick = () => window.print();
  $("#more").onclick = moreDialog;
  const review = (on) => async () => { try { const r = await api(`/api/cases/${c.id}/reviewed`, { method: "POST", json: { reviewed: on } }); state.case.reviewed_at = r.reviewed_at; drawCase(state.case, tab); announce(on ? "Marked as reviewed." : "Review mark removed."); } catch (e) { toast(e.message, true); } };
  if ($("#markReviewed")) $("#markReviewed").onclick = review(true);
  if ($("#unreview")) $("#unreview").onclick = review(false);
  $("#pane").addEventListener("input", () => { if (state.editing) $("#editState").textContent = "You have unsaved changes."; });
  drawPane(tab);
  $("#edit").hidden = !$("#pane [data-path]"); // only the tabs made of case text can be edited
}

function setEditing(on) {
  if (on && !state.editing) state.before = editedText();
  state.editing = on;
  $("#editbar").hidden = !on; $("#pane").classList.toggle("editing", on);
  $("#edit").disabled = on;
  $$("#pane [data-path]").forEach((el) => {
    el.contentEditable = on ? "plaintext-only" : "false";
    if (on) { el.setAttribute("role", "textbox"); el.setAttribute("aria-multiline", "true"); el.setAttribute("aria-label", "Edit: " + pathLabel(el.dataset.path)); }
    else ["role", "aria-multiline", "aria-label"].forEach((a) => el.removeAttribute(a));
  });
  if (on) { announce("Editing is on. Press Save changes when you are done."); $("#pane [data-path]")?.focus?.(); }
}

function ed(path, text, tag = "div", cls = "") {
  return `<${tag} class="ed ${cls}" data-path="${path}">${esc(text)}</${tag}>`;
}
function edLines(path, arr, ordered = false) {
  const t = ordered ? "ol" : "ul";
  return `<${t}>${(arr || []).map((x, i) => `<li>${ed(`${path}.${i}`, x, "span")}</li>`).join("")}</${t}>`;
}
function aiBox(part, placeholder, note = "") {
  const live = state.case?.share_url ? " The student link is on, so students see the revised text straight away. You can undo a revision." : "";
  return `${note || live ? `<p class="small muted no-print ai-note">${esc(note)}${esc(live)}</p>` : ""}<div class="ai-box no-print"><label class="sr-only" for="aiInstr">Tell the AI what to change</label><input type="text" id="aiInstr" placeholder="${esc(placeholder)}" autocomplete="off"><button class="btn small" id="aiGo" data-part="${part}" type="button">${icon("sparkles")} Revise with AI</button></div>${aiNotice()}`;
}

// Numbers line up on the right. The first column is the row label, so it stays on the left.
const NUMERIC = /^[\s(+\-−–]*[$€£₹¥]?\s*\d[\d,.\s]*\s*(?:%|x|bn|m|k|pp|bps)?\)?\s*$/i;
const numericCol = (e, j) => j > 0 && (e.rows || []).length > 0 && e.rows.every((r) => r[j] == null || r[j] === "" || NUMERIC.test(String(r[j])));

// A case drafted from a news item that could not be read stores {"title","url"} as its reference.
function sourceLine(kind, ref) {
  let url = ref, label = ref;
  if (kind === "event") {
    try { const e = JSON.parse(ref); url = e.url; label = e.title || e.url; } catch {}
  }
  const link = safeUrl(url) ? `<a href="${esc(url)}" target="_blank" rel="noopener noreferrer">${esc(label)}</a>` : esc(label);
  return `Type: ${esc(kind === "event" ? "news event" : kind)}${link ? " &middot; " + link : ""}`;
}

function drawPane(tab) {
  const p = state.pkg, bp = p.blueprint || {}, n = p.narrative || {}, ex = p.exhibits || {}, tn = p.teaching_note || {};
  const pane = $("#pane");
  if (tab === "case") {
    const qq = p.quality || {}, bad = (qq.checks || []).filter((x) => !x.passed).length, made = (qq.illustrative_elements || []).length;
    pane.innerHTML = ((bad || made) ? `<div class="case-notice no-print">${bad ? `<b>${bad} quality check${bad === 1 ? "" : "s"} need${bad === 1 ? "s" : ""} attention.</b> ` : ""}${made ? `${made} detail${made === 1 ? " is" : "s are"} illustrative (invented by the AI). ` : ""}<button class="linkbtn" type="button" data-goto="quality">See the quality check</button></div>` : "")
      + aiBox("narrative", "e.g. Make the opening more dramatic, or add more detail about competitors") + `<div class="doc">
      ${ed("blueprint.title", bp.title, "h2", "doc-title")}${bp.subtitle ? ed("blueprint.subtitle", bp.subtitle, "p", "subtitle") : ""}
      <div class="disclaimer">Prepared by ${esc(state.me.name)}${state.me.institution ? ", " + esc(state.me.institution) : ""}. This case was developed solely as the basis for class discussion. It is not intended to serve as an endorsement, source of primary data, or illustration of effective or ineffective management.</div>
      ${ed("narrative.opening", n.opening)}
      ${(n.sections || []).map((s, i) => `${ed(`narrative.sections.${i}.heading`, s.heading, "h2")}${ed(`narrative.sections.${i}.body`, s.body)}`).join("")}
      <h2>The Decision</h2>${ed("narrative.closing", n.closing)}
      <details class="no-print"><summary>Case design (blueprint): dilemma, options and objectives</summary>
        <p><b>Protagonist:</b> ${esc(bp.protagonist?.name)}, ${esc(bp.protagonist?.title)}. <span class="muted">${esc(bp.protagonist?.background)}</span></p>
        <p><b>Decision question:</b> ${ed("blueprint.decision_question", bp.decision_question, "span")}</p>
        <p><b>Central dilemma:</b> ${ed("blueprint.central_dilemma", bp.central_dilemma, "span")}</p>
        <p><b>Options:</b></p><ul>${(bp.options || []).map((o) => `<li><b>${esc(o.name)}</b>: ${esc(o.description)}</li>`).join("")}</ul>
        <p><b>Learning objectives:</b></p>${edLines("blueprint.learning_objectives", bp.learning_objectives)}
        <p><b>Frameworks:</b> ${esc((bp.frameworks || []).join(", "))}</p><p><b>Fits courses:</b> ${esc((bp.courses || []).join(", "))}</p>
      </details></div>`;
  } else if (tab === "exhibits") {
    pane.innerHTML = aiBox("exhibits", "e.g. Add a 5-year income statement, or convert figures to US dollars") + `<div class="doc wide">${(ex.exhibits || []).map((e, i) => `
      <h2>Exhibit ${i + 1}: ${ed(`exhibits.exhibits.${i}.title`, e.title, "span")}</h2>
      <div class="table-wrap tall" tabindex="0" role="region" aria-label="Exhibit ${i + 1}, scrolls sideways if it is wide"><table class="ex"><caption class="sr-only">Exhibit ${i + 1}: ${esc(e.title)}</caption><thead><tr>${(e.columns || []).map((h, j) => `<th scope="col"${numericCol(e, j) ? ` class="num"` : ""}>${ed(`exhibits.exhibits.${i}.columns.${j}`, h, "span")}</th>`).join("")}</tr></thead>
      <tbody>${(e.rows || []).map((r, ri) => `<tr>${(e.columns || []).map((_, j) => `<td${numericCol(e, j) ? ` class="num"` : ""}>${ed(`exhibits.exhibits.${i}.rows.${ri}.${j}`, r[j] ?? "", "span")}</td>`).join("")}</tr>`).join("")}</tbody></table></div>
      ${e.note ? `<div class="ex-note">Note: ${ed(`exhibits.exhibits.${i}.note`, e.note, "span")}</div>` : ""}
      <div class="ex-note">Source: ${ed(`exhibits.exhibits.${i}.source`, e.source, "span")}</div>`).join("") || "<p>No exhibits.</p>"}</div>`;
  } else if (tab === "stakeholders") {
    pane.innerHTML = aiBox("exhibits", "e.g. Add the perspective of a regulator, or of employees", "Stakeholders are written together with the exhibits, so this revises both.") + `<div class="doc"><h2 class="doc-title">Stakeholder perspectives</h2>${(ex.stakeholders || []).map((s, i) => `
      <article class="stake">${ed(`exhibits.stakeholders.${i}.name`, s.name, "h3")}<div class="muted">${ed(`exhibits.stakeholders.${i}.role`, s.role, "span")} &middot; Influence: ${ed(`exhibits.stakeholders.${i}.influence`, s.influence, "span")}</div>
      <p><b>Interests:</b> ${ed(`exhibits.stakeholders.${i}.interests`, s.interests, "span")}</p>
      <p><b>Likely position:</b> ${ed(`exhibits.stakeholders.${i}.position`, s.position, "span")}</p>
      ${ed(`exhibits.stakeholders.${i}.quote`, s.quote, "p", "quote")}</article>`).join("")}</div>`;
  } else if (tab === "tn") {
    const total = (tn.session_plan || []).reduce((a, s) => a + (Number(s.minutes) || 0), 0);
    pane.innerHTML = aiBox("teaching_note", "e.g. Make it a 60-minute session, or add a role-play exercise") + `<div class="doc">
      <div class="tn-banner" role="note">${icon("lock")}<span>Teaching note: for instructors only. Students don't see this unless you choose to share it.</span></div>
      <h2 class="doc-title">Teaching note</h2>
      <h2>Synopsis</h2>${ed("teaching_note.synopsis", tn.synopsis)}
      <h2>Audience and positioning</h2>${ed("teaching_note.audience", tn.audience)}
      <h2>Learning objectives</h2>${edLines("teaching_note.learning_objectives", tn.learning_objectives)}
      <h2>Assignment questions</h2>${edLines("teaching_note.assignment_questions", tn.assignment_questions, true)}
      <h2>Suggested pre-reading</h2>${edLines("teaching_note.pre_reading", tn.pre_reading)}
      <h2>Session plan (${total} minutes)</h2>${(tn.session_plan || []).map((s, i) => `<h3>${ed(`teaching_note.session_plan.${i}.segment`, s.segment, "span")} &middot; ${esc(s.minutes)} min</h3>
        ${edLines(`teaching_note.session_plan.${i}.questions`, s.questions)}${ed(`teaching_note.session_plan.${i}.instructor_notes`, s.instructor_notes, "p", "muted")}`).join("")}
      <h2>Analysis and model answers</h2>${(tn.analysis || []).map((a, i) => `<h3>${ed(`teaching_note.analysis.${i}.question`, a.question, "span")}</h3>${ed(`teaching_note.analysis.${i}.model_answer`, a.model_answer)}`).join("")}
      <h2>Quantitative walkthrough</h2>${ed("teaching_note.quantitative_walkthrough", tn.quantitative_walkthrough)}
      <h2>Board plan</h2>${ed("teaching_note.board_plan", tn.board_plan)}
      <h2>Epilogue</h2>${ed("teaching_note.epilogue", tn.epilogue)}
      <h2>Assessment rubric</h2><div class="table-wrap" tabindex="0" role="region" aria-label="Assessment rubric, scrolls sideways if it is wide"><table class="ex rubric"><caption class="sr-only">Assessment rubric</caption><thead><tr><th scope="col">Criterion</th><th scope="col">Excellent</th><th scope="col">Adequate</th><th scope="col">Weak</th></tr></thead><tbody>
      ${(tn.rubric || []).map((r, i) => `<tr>${["criterion", "excellent", "adequate", "weak"].map((k) => `<td>${ed(`teaching_note.rubric.${i}.${k}`, r[k], "span")}</td>`).join("")}</tr>`).join("")}</tbody></table></div></div>`;
  } else if (tab === "materials") {
    pane.innerHTML = `<div class="m-gallery" aria-busy="true"><span class="sr-only" role="status">Loading</span>${[1, 2, 3, 4].map(() => `<div class="card"><div class="skeleton title"></div><div class="skeleton"></div><div class="skeleton short"></div></div>`).join("")}</div>`;
    drawMaterials(state.case, pane).catch((e) => { pane.innerHTML = `<div class="card"><p>${esc(e.message)}</p></div>`; });
  } else if (tab === "quality") {
    const q = p.quality || {};
    pane.innerHTML = `<div class="card quality"><div class="q-head"><div class="score-ring" aria-label="Overall score ${esc(q.overall_score ?? "unknown")} out of 100">${esc(q.overall_score ?? "–")}<span class="muted">/100</span></div>
      <div><h2>Quality check</h2><p class="muted">An automatic editorial review. Please read the case yourself before teaching it.</p></div></div>
      <ul class="q-checks">${(q.checks || []).map((c) => `<li class="check ${c.passed ? "y" : "n"}"><span class="mark">${icon(c.passed ? "check-circle" : "alert-triangle")}<span class="sr-only">${c.passed ? "Passed:" : "Needs attention:"}</span></span><div><b>${esc(c.name)}</b><div class="muted small">${esc(c.note)}</div></div></li>`).join("")}</ul>
      <h3>Faithfulness to the source</h3><p>${esc(q.source_fidelity)}</p>
      <h3>Illustrative (invented) details to be aware of</h3>${(q.illustrative_elements || []).length ? claimLegend() : ""}<ul class="claim-list">${(q.illustrative_elements || []).map((x) => `<li>${claimChip("assumption", "Illustrative")} ${esc(x)}</li>`).join("") || "<li>None reported.</li>"}</ul>
      <h3>Suggestions</h3><ul>${(q.suggestions || []).map((x) => `<li>${esc(x)}</li>`).join("")}</ul>
      ${p.models ? `<p class="small muted">Written with: ${esc([...new Set(Object.values(p.models).map((m) => `${m.provider} (${m.model})`))].join(", "))}</p>` : ""}</div>`;
  } else if (tab === "source") {
    const a = p.analysis || {};
    pane.innerHTML = `<div class="card"><h2>Source</h2><p class="muted" style="overflow-wrap:anywhere">${sourceLine(state.case.source_kind, state.case.source_ref)}</p>
      <h3>Key facts we found</h3>${claimLegend()}<ul class="claim-list">${(a.key_facts || []).map((x) => `<li>${claimChip("evidence")} ${esc(x)}</li>`).join("")}</ul>
      <h3>Figures</h3><ul class="claim-list">${(a.figures || []).map((f) => `<li>${claimChip("evidence")} <b>${esc(f.label)}:</b> ${esc(f.value)} <span class="muted small">"${esc(f.source_quote)}"</span></li>`).join("")}</ul>
      <details><summary>Full source text</summary><div class="preview" style="max-height:500px">${esc(state.case.source_text)}</div></details></div>`;
  }
  buildOutline();
  $$("[data-goto]").forEach((b) => (b.onclick = () => $(`.tabs button[data-t="${b.dataset.goto}"]`)?.click()));
  const go = $("#aiGo");
  if (go) {
    const run = async () => {
      const instr = $("#aiInstr").value.trim();
      if (!instr) return toast("Type what you'd like to change first.", true);
      if (!(await leaveEdits("The AI revision will replace your unsaved edits. Continue without saving them?"))) return;
      const nav = state.nav;
      busy(go, true, "Revising… (1-3 min)");
      try {
        const was = structuredClone(state.pkg[go.dataset.part]);
        const r = await api(`/api/cases/${state.case.id}/refine`, { method: "POST", json: { part: go.dataset.part, instruction: instr } });
        state.pkg[r.part] = r.value;
        toast(r.demo ? "Demo mode: no changes were made." : "Done! Your case was revised. (Earlier version saved in History.)");
        const c = await api("/api/cases/" + state.case.id); if (nav === state.nav) drawCase(c, tab);
        if (!r.demo && nav === state.nav) showRevision(c, r.part, was, r.value);
      } catch (e) { toast(e.message, true); busy(go, false); }
    };
    go.onclick = run; $("#aiInstr").onkeydown = (e) => e.key === "Enter" && run();
  }
}

// "What the AI changed": the places whose text is different, with the old text, and one click to undo.
const pathLabel = (k) => k.split(".").map((s) => (/^\d+$/.test(s) ? String(+s + 1) : s.replace(/_/g, " "))).join(" \u203a ");
function showRevision(c, part, before, after) {
  const flat = (v, p = "") => (v && typeof v === "object" ? Object.entries(v).flatMap(([k, x]) => flat(x, p ? p + "." + k : k)) : [[p, String(v ?? "")]]);
  const was = new Map(flat(before)), now = new Map(flat(after)), rows = [];
  for (const [k, v] of now) if (was.get(k) !== v) rows.push([k, was.get(k) || "", v]);
  for (const [k, v] of was) if (!now.has(k)) rows.push([k, v, ""]);
  if (!rows.length) return;
  modal(`<h2>What the AI changed</h2><p class="muted">${rows.length} place${rows.length === 1 ? "" : "s"} changed. The version before is also in History.</p>
    <div class="rev-list">${rows.slice(0, 12).map(([k, o, n]) => `<div class="rev"><div class="small muted">${esc(pathLabel(k))}</div>${o ? `<p class="rev-old"><del>${esc(o.slice(0, 300))}</del></p>` : ""}${n ? `<p class="rev-new">${esc(n.slice(0, 300))}</p>` : ""}</div>`).join("")}${rows.length > 12 ? `<p class="muted small">\u2026and ${rows.length - 12} more.</p>` : ""}</div>
    <div class="actions"><button class="btn ghost" id="revUndo" type="button">Undo this revision</button><button class="btn" data-close>Keep it</button></div>`);
  $("#revUndo").onclick = async () => {
    const b = $("#revUndo"); busy(b, true, "Undoing\u2026");
    try {
      const full = structuredClone((await api("/api/cases/" + c.id)).package); full[part] = before;
      await api("/api/cases/" + c.id, { method: "PUT", json: { package: full, note: "Undid an AI revision" } });
      closeModal(); toast("Revision undone."); viewCase(c.id);
    } catch (e) { toast(e.message, true); busy(b, false); }
  };
}

// The outline beside the case: its sections, exhibits and questions. Built from the headings that are on the page.
let outlineOff = null;
function buildOutline() {
  outlineOff?.(); outlineOff = null;
  const box = $("#outlineBox"), list = $("#outline");
  const heads = $$("#pane .doc :is(h2:not(.doc-title), .stake > h3)");
  box.hidden = heads.length < 2;
  if (box.hidden) return;
  heads.forEach((h, i) => { h.id = h.id || "o-" + i; h.tabIndex = -1; });
  list.innerHTML = heads.map((h) => `<li><button type="button" data-o="${h.id}">${esc(h.textContent.trim().replace(/\s+/g, " ").slice(0, 80))}</button></li>`).join("");
  const buttons = $$("button", list);
  buttons.forEach((b) => (b.onclick = () => {
    const h = $("#" + b.dataset.o);
    h.scrollIntoView({ behavior: reduceMotion() ? "auto" : "smooth", block: "start" });
    h.focus({ preventScroll: true });
  }));
  // The current section is the last heading that has reached the top of the screen.
  let queued = false;
  const mark = () => {
    queued = false;
    if (!box.isConnected) return outlineOff?.();
    let now = 0;
    heads.forEach((h, i) => { if (h.getBoundingClientRect().top <= 140) now = i; });
    buttons.forEach((b, i) => { if (i === now) b.setAttribute("aria-current", "location"); else b.removeAttribute("aria-current"); });
  };
  const onScroll = () => { if (!queued) { queued = true; requestAnimationFrame(mark); } };
  window.addEventListener("scroll", onScroll, { passive: true });
  outlineOff = () => window.removeEventListener("scroll", onScroll);
  mark();
}

function setPath(obj, path, value) {
  const keys = path.split("."); let o = obj;
  for (let i = 0; i < keys.length - 1; i++) { const k = /^\d+$/.test(keys[i]) ? +keys[i] : keys[i]; if (o[k] == null) o[k] = /^\d+$/.test(keys[i + 1]) ? [] : {}; o = o[k]; }
  const last = keys[keys.length - 1]; o[/^\d+$/.test(last) ? +last : last] = value;
}

async function saveEdits() {
  const pkg = structuredClone(state.pkg);
  editedFields().forEach(([path, text]) => setPath(pkg, path, text.replace(/\n{3,}/g, "\n\n").trim()));
  const b = $("#save"); busy(b, true, "Saving…");
  const nav = state.nav, tab = state.tab;
  try {
    await api("/api/cases/" + state.case.id, { method: "PUT", json: { package: pkg } });
    toast("Saved."); const c = await api("/api/cases/" + state.case.id);
    if (nav === state.nav) drawCase(c, tab);
  } catch (e) { toast(e.message, true); busy(b, false); }
}

const localUrl = (u) => (u ? u.replace(/^https?:\/\/[^/]+/, location.origin) : u);
function shareDialog() {
  const c = state.case; c.share_url = localUrl(c.share_url);
  const opt = (id, on, label, hint) => `<label class="opt"><input type="checkbox" id="${id}" ${on ? "checked" : ""}><span>${label}${hint ? ` <span class="hint">${hint}</span>` : ""}</span></label>`;
  modal(`<h2>Share with students</h2>
    <p class="muted">Students open the link in any browser. No account needed. Anyone who has the link can see the case and exhibits, and the teaching note only if you tick it. Study cards and the infographic are included only if you tick them. Role-play briefs, quiz answers and the source are never shared. Review the case first.</p>
    ${(() => {
      const q = c.package?.quality || {}, bad = (q.checks || []).filter((x) => !x.passed);
      return callout(bad.length || !c.reviewed_at ? "warn" : "info", `<b>Quality check: ${esc(q.overall_score ?? "not available")}${q.overall_score != null ? "/100" : ""}.</b> ${bad.length ? `${bad.length} check${bad.length === 1 ? "" : "s"} need${bad.length === 1 ? "s" : ""} attention: ${esc(bad.map((x) => x.name).join(", "))}.` : "All checks passed."}
        ${c.reviewed_at ? "You have marked this case as reviewed." : "You have not marked this case as reviewed yet."} Students always see the current version, so changes you save later appear for them straight away.`);
    })()}
    <p class="muted small">Turning the link off and on again creates a new link: links you have already handed out stop working.</p>
    ${opt("shOn", c.share_url, "Turn on the student link")}
    ${opt("shTn", c.share_teaching_note, "Also include the teaching note", "(only for co-instructors)")}
    ${opt("shCards", c.share_cards, "Also include the study cards", "(if you have made them)")}
    ${opt("shIg", c.share_infographic, "Also include the infographic", "(if you have made it)")}
    ${opt("shSnap", c.share_snapshot, "Also include the case overview", "(if you have made it)")}
    <div id="shLink" class="share-link"></div>
    <div id="shUsage" class="small muted" aria-live="polite"></div>
    <div class="actions"><button class="btn" id="shSave">Save</button><button class="btn ghost" data-close>Close</button></div>`);
  const show = (url) => {
    $("#shLink").innerHTML = url ? `<div class="row"><input type="text" readonly value="${esc(url)}" id="shUrl" aria-label="Student link"><button class="btn small" id="copy" style="flex:0 0 auto">${icon("copy")} Copy link</button></div><p class="small" style="margin:8px 0 0"><a href="${esc(url)}" target="_blank" rel="noopener">Preview what students see ${icon("external-link", "sm")}</a></p>` : `<p class="muted">The link is off.</p>`;
    if (url) $("#copy").onclick = () => { navigator.clipboard.writeText(url); toast("Link copied. Paste it into your LMS or email."); };
  };
  show(c.share_url);
  if (c.share_url) api(`/api/cases/${c.id}/usage`).then((u) => {
    const top = Math.max(1, ...u.days.map((d) => d.opens));
    $("#shUsage").innerHTML = `<h3 class="small">How the link is being used</h3>${u.opens ? `<p>Opened <b>${u.opens}</b> time${u.opens === 1 ? "" : "s"} in the last 14 days.</p>
      <div class="usage-bars" role="img" aria-label="Opens per day: ${esc(u.days.map((d) => d.day + " " + d.opens).join(", "))}">${u.days.map((d) => `<span title="${esc(d.day)}: ${d.opens}" style="height:${Math.max(8, Math.round((d.opens / top) * 100))}%"></span>`).join("")}</div>
      ${u.clear_yes + u.clear_no ? `<p>${u.clear_yes} of ${u.clear_yes + u.clear_no} students said the case was clear.</p>` : ""}` : "<p>No one has opened the link yet.</p>"}
      <p>Only totals are counted. No names, cookies or addresses are stored.</p>`;
  }).catch(() => {});
  $("#shSave").onclick = async () => {
    const r = await api(`/api/cases/${c.id}/share`, { method: "POST", json: { enabled: $("#shOn").checked, include_teaching_note: $("#shTn").checked, include_cards: $("#shCards").checked, include_infographic: $("#shIg").checked, include_snapshot: $("#shSnap").checked } });
    c.share_url = localUrl(r.share_url); c.share_teaching_note = $("#shTn").checked; c.share_cards = $("#shCards").checked; c.share_infographic = $("#shIg").checked; c.share_snapshot = $("#shSnap").checked; show(c.share_url); toast(r.share_url ? "Student link is on." : "Student link turned off.");
  };
}

function downloadDialog() {
  const id = state.case.id;
  const keep = state.editing ? " download" : ""; // without it the browser warns about leaving the page
  modal(`<h2>Export</h2><p class="muted">Word files open in Microsoft Word, Google Docs and LibreOffice, so you can format them your way.</p>
    <div class="actions" style="flex-direction:column;align-items:stretch">
      <a class="btn" href="/api/cases/${id}/export?part=case"${keep}>${icon("download")} Student case + exhibits (Word)</a>
      <a class="btn ghost" href="/api/cases/${id}/export?part=tn"${keep}>${icon("download")} Teaching note only (Word)</a>
      <a class="btn ghost" href="/api/cases/${id}/export?part=all"${keep}>${icon("download")} Full package (Word)</a>
      <button class="btn ghost" id="pdf">${icon("printer")} Print or save as PDF (current tab)</button>
    </div><div class="actions"><button class="btn ghost" data-close>Close</button></div>`);
  $("#pdf").onclick = () => { closeModal(); setTimeout(() => window.print(), 200); };
}

async function moreDialog() {
  const c = state.case;
  const vs = await api(`/api/cases/${c.id}/versions`);
  modal(`<h2>History</h2><p class="muted">The first draft and the 19 newest versions are kept (fewer if your storage fills up). Restore any of them.</p>
    <div style="max-height:300px;overflow:auto">${vs.map((v, i) => `<div class="case-item"><div><b>${esc(v.note)}</b><div class="small muted">${when(v.created_at)}</div></div>${i ? `<button class="btn ghost small" data-v="${v.id}">Restore</button>` : `<span class="pill ready">Current</span>`}</div>`).join("")}</div>
    <div class="actions"><button class="btn danger small" id="delCase">${icon("trash")} Delete this case</button><button class="btn ghost" data-close>Close</button></div>`);
  $$("[data-v]").forEach((b) => (b.onclick = async () => { if (!(await leaveEdits("Restoring replaces your unsaved edits. Continue without saving them?"))) return; await api(`/api/cases/${c.id}/versions/${b.dataset.v}/restore`, { method: "POST" }); closeModal(); toast("Version restored."); viewCase(c.id); }));
  $("#delCase").onclick = () => deleteCase(c);
}

async function deleteCase(c) {
  if (!(await ask(`"${c.title}" and all its versions will be deleted. This can't be undone.`, { title: "Delete this case?", confirmLabel: "Delete case" }))) return;
  await api("/api/cases/" + c.id, { method: "DELETE" }); state.editing = false; closeModal(); toast("Case deleted."); location.hash = "#/cases";
}
