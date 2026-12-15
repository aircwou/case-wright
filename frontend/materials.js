/* Optional learning materials made from a case: choosing, generating and showing them.
   Loaded before app.js; everything here runs only once app.js has defined its helpers. */
"use strict";

const MATERIALS = [
  ["cards", "Study cards", "Revision cards on the ideas, facts and judgement calls in the case."],
  ["roleplay", "Role-play", "Roles with private briefs, a timed flow, debrief and evaluation criteria."],
  ["classroom", "Classroom materials", "Group activities, debates, a quiz with answers and reflection questions."],
  ["infographic", "Infographic", "Key figures, charts, a timeline and the options at a glance."],
];
const materialLabel = (kind) => MATERIALS.find(([k]) => k === kind)[1];
const words = (t) => String(t || "").replace(/_/g, " ").replace(/^./, (c) => c.toUpperCase());
const bullets = (title, items) => ((items || []).length ? `<h3>${title}</h3><ul>${items.map((x) => `<li>${esc(x)}</li>`).join("")}</ul>` : "");

// Step 2 of the wizard. Nothing is ticked unless the professor ticks it.
function materialChoices() {
  return `<fieldset class="choose"><legend>Learning materials <span class="hint">(optional: made after the case is written)</span></legend>
    ${MATERIALS.map(([k, name, about]) => `<label><input type="checkbox" name="material" value="${k}"> <span><b>${name}</b><span class="hint">${about}</span></span></label>`).join("")}</fieldset>`;
}
const chosenMaterials = () => $$("input[name=material]:checked").map((el) => el.value);

/* ------------------------------------------------------------------ study cards */
const cardFace = (c, answer) => `<div class="small muted">${esc(words(c.type))}${c.basis ? " · " + esc(c.basis) : ""}</div>
  <p class="front">${esc(c.front)}</p>${answer ? `<div class="back">${para(c.back)}</div>` : ""}`;

// One card at a time on screen; every card with its answer on paper.
// `mine` (student pages only) keeps which cards the reader has marked as known.
function cardViewer(box, cards, mine) {
  const types = [...new Set(cards.map((c) => c.type))];
  box.innerHTML = `<div class="no-print">
      <div class="field"><select class="f-type" aria-label="Type of card"><option value="">All cards</option>${types.map((t) => `<option value="${esc(t)}">${esc(words(t))}</option>`).join("")}</select></div>
      <div class="flash" aria-live="polite"></div>
      <div class="actions"><button class="btn ghost small f-prev">← Previous</button><button class="btn small f-flip">Show answer</button><button class="btn ghost small f-next">Next →</button>${mine ? `<button class="btn ghost small f-know"></button>` : ""}<span class="muted small f-count"></span></div>
    </div>
    <div class="print-only">${cards.map((c) => `<div class="stake">${cardFace(c, true)}</div>`).join("")}</div>`;
  let shown = cards, i = 0, open = false;
  const draw = () => {
    $(".flash", box).innerHTML = cardFace(shown[i], open);
    $(".f-flip", box).textContent = open ? "Hide answer" : "Show answer";
    $(".f-count", box).textContent = `Card ${i + 1} of ${shown.length}`;
    if (!mine) return;
    const known = mine.known.includes(shown[i].front);
    $(".f-know", box).textContent = known ? "✓ Known" : "I know this";
    $(".f-know", box).setAttribute("aria-pressed", String(known));
    $(".f-count", box).textContent += ` · ${cards.filter((c) => mine.known.includes(c.front)).length} of ${cards.length} known`;
  };
  const move = (by) => { i = (i + by + shown.length) % shown.length; open = false; draw(); };
  $(".f-prev", box).onclick = () => move(-1);
  $(".f-next", box).onclick = () => move(1);
  $(".f-flip", box).onclick = () => { open = !open; draw(); };
  if (mine) $(".f-know", box).onclick = () => {
    const at = mine.known.indexOf(shown[i].front);
    if (at < 0) mine.known.push(shown[i].front); else mine.known.splice(at, 1);
    mine.save(); draw();
  };
  box.onkeydown = (e) => { if (e.target.tagName !== "SELECT" && (e.key === "ArrowLeft" || e.key === "ArrowRight")) move(e.key === "ArrowLeft" ? -1 : 1); };
  $(".f-type", box).onchange = (e) => { shown = cards.filter((c) => !e.target.value || c.type === e.target.value); i = 0; open = false; draw(); };
  draw();
}

/* ------------------------------------------------------------------ role-play and classroom */
function rolePlay(m) {
  return `<h2>${esc(m.title)}</h2>${para(m.scenario)}<h3>Background</h3>${para(m.background)}
    ${bullets("Learning objectives", m.learning_objectives)}
    ${(m.roles || []).map((r) => `<div class="stake handout"><h3>Role: ${esc(r.name)}</h3>${para(r.responsibilities)}${para(r.public_context)}
      <details><summary>Private brief (give only to this role)</summary>${para(r.private_brief)}${bullets("Your objectives", r.objectives)}${bullets("Your constraints", r.constraints)}</details></div>`).join("")}
    <div class="tn-banner">For the instructor</div>${para(m.instructor_guidance)}
    <h3>Suggested flow</h3><ol>${(m.flow || []).map((f) => `<li><b>${esc(f.phase)}</b> (${esc(f.minutes)} min): ${esc(f.activity)}</li>`).join("")}</ol>
    ${bullets("Decision points", m.decision_points)}${bullets("Conflicting interests", m.tensions)}${bullets("Discussion prompts", m.discussion_prompts)}${bullets("Debrief questions", m.debrief_questions)}
    <h3>Evaluation criteria</h3><div class="table-wrap"><table class="ex"><thead><tr><th>Criterion</th><th>Excellent</th><th>Adequate</th><th>Weak</th></tr></thead><tbody>
    ${(m.evaluation || []).map((r) => `<tr>${["criterion", "excellent", "adequate", "weak"].map((k) => `<td>${esc(r[k])}</td>`).join("")}</tr>`).join("")}</tbody></table></div>`;
}

function classroom(m) {
  const letter = (i) => String.fromCharCode(65 + i);
  return `${(m.activities || []).map((a) => `<h2>${esc(a.title)} <span class="muted small">${esc(a.type)} · ${esc(a.minutes)} min</span></h2>
      <p class="muted">${esc(a.objective)}</p>${para(a.instructions)}${bullets("Prompts", a.prompts)}
      ${a.guidance ? `<details><summary>Instructor guidance</summary>${para(a.guidance)}</details>` : ""}`).join("")}
    <h2>Knowledge check</h2>${(m.quiz || []).map((q, n) => `<p><b>${n + 1}. ${esc(q.question)}</b></p><ol type="A">${q.choices.map((x) => `<li>${esc(x)}</li>`).join("")}</ol>
      <details><summary>Answer</summary><p><b>${letter(q.answer)}.</b> ${esc(q.explanation)}${q.basis ? ` <span class="muted small">(${esc(q.basis)})</span>` : ""}</p></details>`).join("")}
    ${bullets("Reflection questions", m.reflection_questions)}`;
}

/* ------------------------------------------------------------------ infographic */
// One poster per case, drawn with plain HTML and CSS (no drawing library): a title band, a coloured
// numbered section for each panel, and the dilemma in a closing band. Every piece of text goes through
// esc(), and the only numbers put into styles are ones this code computes.
const IG_ICONS = {
  figures: '<path d="M5 9h14M5 15h14M10 3 8 21M16 3l-2 18"/>',
  chart: '<path d="M4 20V10M10 20V4M16 20v-8M22 20H2"/>',
  timeline: '<circle cx="12" cy="12" r="9"/><path d="M12 7v5l3 2"/>',
  stakeholders: '<circle cx="9" cy="8" r="3.5"/><path d="M2.5 20c0-3.6 2.9-6 6.5-6s6.5 2.4 6.5 6"/><circle cx="17.5" cy="9" r="2.5"/><path d="M17 14.2c2.9.2 4.5 2.2 4.5 5"/>',
  options: '<path d="M12 3v6M12 9 5 15v6M12 9l7 6v6M9 6l3-3 3 3"/>',
};
const igIcon = (type) => `<svg viewBox="0 0 24 24" width="22" height="22" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true">${IG_ICONS[type] || IG_ICONS.figures}</svg>`;

const igFigures = (items) => `<div class="ig-figures">${items.map((x) => `<div class="ig-fig"><b>${esc(x.value || x.label)}</b>
  <span>${esc(x.value ? x.label : "")}</span>${x.detail ? `<small>${esc(x.detail)}</small>` : ""}</div>`).join("")}</div>`;

function igChart(items) {
  const values = items.map((x) => Number(x.value)), top = Math.max(...values, 0) || 1, best = values.indexOf(Math.max(...values));
  return `<div class="ig-bars" role="list">${items.map((x, i) => {
    const h = Math.max(4, Math.round((Math.max(values[i], 0) / top) * 100));
    return `<div class="ig-bar${i === best ? " top" : ""}" role="listitem"><b>${esc(x.value)}</b>
      <div class="ig-col"><i style="--h:${h}%"></i></div><span>${esc(x.label)}</span></div>`;
  }).join("")}</div>`;
}

const igTimeline = (items) => `<ol class="ig-steps" style="--n:${items.length}">${items.map((x) => `<li><b>${esc(x.label)}</b>
  <span>${esc(x.detail || x.value)}</span></li>`).join("")}</ol>`;

const igPeople = (items) => `<ul class="ig-people">${items.map((x, i) => `<li class="ig-c${i % 5}"><span class="ig-avatar" aria-hidden="true">${esc([...x.label.trim()][0] || "?")}</span>
  <div><b>${esc(x.label)}</b><span>${esc(x.detail || x.value)}</span></div></li>`).join("")}</ul>`;

const igOptions = (items) => `<ul class="ig-options">${items.map((x, i) => `<li class="ig-c${i % 5}"><span class="ig-letter" aria-hidden="true">${String.fromCharCode(65 + i)}</span>
  <div><b>${esc(x.label)}</b><span>${esc(x.detail || x.value)}</span></div></li>`).join("")}</ul>`;

const IG_BODY = { figures: igFigures, chart: igChart, timeline: igTimeline, stakeholders: igPeople, options: igOptions };

async function infographic(box, m) {
  box.innerHTML = `<article class="ig">
    <header class="ig-head"><span class="ig-kicker">Case at a glance</span><h2 class="ig-title">${esc(m.title)}</h2></header>
    <div class="ig-grid">${m.panels.map((p, i) => `<section class="ig-panel ig-p-${esc(p.type)} ig-c${i % 5}">
      <h3><span class="ig-no" aria-hidden="true">${i + 1}</span>${igIcon(p.type)}<span>${esc(p.title)}</span></h3>
      ${(IG_BODY[p.type] || igFigures)(p.items)}</section>`).join("")}</div>
    <footer class="ig-foot"><span class="ig-kicker">The decision</span><p>${esc(m.takeaway)}</p></footer>
    <p class="ig-actions no-print"><button class="btn ghost small" type="button">Print or save as PDF</button></p></article>`;
  $(".ig-actions button", box).onclick = () => window.print();
}

/* ------------------------------------------------------------------ the Study materials page */
// #/materials lists the finished cases; #/materials/<id> shows one case's materials.
async function viewMaterials(cid) {
  const nav = state.nav;
  if (cid) {
    const c = await api(`/api/cases/${cid}`);
    if (nav !== state.nav) return;
    if (c.status !== "ready") { location.hash = "#/case/" + c.id; return; }
    app.innerHTML = `<header class="page-hero no-print"><a href="#/materials" class="crumb">← Study materials</a><h1>${esc(c.title)}</h1>
      <div class="toolbar"><a class="btn ghost small" href="#/case/${c.id}">Open the case</a></div></header><div id="pane"></div>`;
    return drawMaterials(c, $("#pane"));
  }
  const cases = (await api("/api/cases")).filter((c) => c.status === "ready");
  if (nav !== state.nav) return;
  app.innerHTML = `${hero("Study materials")}<div class="card">${cases.length
    ? `<p class="muted">Study cards, role-play and classroom materials. Choose a case to view or make them.</p>
      <input type="text" id="q" aria-label="Search your cases" placeholder="Search your cases…" style="margin-bottom:10px"><div id="list"></div>`
    : `<div class="empty"><p>Materials are made from a finished case, and you have none yet.</p><a class="btn" href="#/new">Create a case</a></div>`}</div>`;
  if (!cases.length) return;
  const row = (c) => `<div class="case-item"><div><a href="#/materials/${c.id}">${esc(c.title)}</a>
    <div class="small muted">${c.made.length ? esc(MATERIALS.filter(([k]) => c.made.includes(k)).map(([, name]) => name).join(" · ")) : "Nothing made yet"}</div></div>
    <a class="btn ghost small" href="#/materials/${c.id}">${c.made.length ? "Open" : "Make"}</a></div>`;
  const draw = () => { const q = $("#q").value.toLowerCase(); $("#list").innerHTML = cases.filter((c) => c.title.toLowerCase().includes(q)).map(row).join("") || `<p class="muted">No match.</p>`; };
  $("#q").oninput = draw; draw();
}

/* ------------------------------------------------------------------ one case's materials (its tab and its page) */
const working = (m) => m && (m.status === "pending" || m.status === "queued" || m.status === "running");

async function drawMaterials(c, pane, show) {
  const nav = state.nav;
  const all = await api(`/api/cases/${c.id}/materials`);
  // The professor may have moved to another page or tab (which replaces the pane) while this was loading.
  if (nav !== state.nav || !pane.isConnected) return;
  show = show || MATERIALS.map(([k]) => k).find((k) => all[k]?.content) || "";
  pane.innerHTML = `<p class="muted no-print">Optional extras made from this case. Making them never changes the case. Check them before you use them: they are AI-written drafts.</p>
    <div class="m-list no-print">${MATERIALS.map(([k, name, about]) => {
      const m = all[k];
      const status = !m ? `<span class="pill">Not made</span>` : working(m) ? `<span class="pill running"><span class="spinner dark"></span> ${m.status === "running" ? "Writing…" : "Waiting"}</span>`
        : m.status === "failed" ? `<span class="pill failed">Needs attention</span>` : `<span class="pill ready">Ready</span>`;
      return `<div class="card"><h3>${name}</h3><p class="muted small">${about}</p><p>${status}</p>
        ${m?.status === "failed" ? `<p class="small">${esc(m.error)}</p>` : ""}${m?.notice ? `<p class="case-notice small">${esc(localTimes(m.notice))}</p>` : ""}
        ${m?.outdated ? `<p class="case-notice small">The case has changed since these were made.</p>` : ""}
        <div class="toolbar">${m?.content ? `<button class="btn small" data-show="${k}">View</button><a class="btn ghost small" href="/api/cases/${c.id}/export?part=${k}">Word</a>` : ""}
        ${working(m) ? "" : `<button class="btn ${m?.content ? "ghost " : ""}small" data-make="${k}">${m?.status === "failed" ? "Try again" : m?.content ? "Regenerate" : "Generate"}</button>`}</div></div>`;
    }).join("")}</div>
    ${aiNotice()}
    ${all[show]?.content ? `<div class="doc"><div class="case-head"><h2 class="doc-title">${materialLabel(show)}</h2><button class="btn ghost small no-print" id="mPrint">Print</button></div><div id="mBody"></div></div>` : ""}`;
  const body = $("#mBody");
  if (body) {
    const content = all[show].content;
    if (show === "cards") cardViewer(body, content.cards);
    else if (show === "infographic") infographic(body, content).catch((e) => toast(e.message, true));
    else body.innerHTML = show === "roleplay" ? rolePlay(content) : classroom(content);
    // Closed sections print as empty, so open them for the printer.
    $("#mPrint").onclick = () => { $$("details", body).forEach((d) => (d.open = true)); window.print(); };
  }
  $$("[data-show]", pane).forEach((b) => (b.onclick = () => drawMaterials(c, pane, b.dataset.show)));
  $$("[data-make]", pane).forEach((b) => (b.onclick = async () => {
    const kind = b.dataset.make, replace = !!all[kind]?.content;
    if (replace && !confirm(`Replace the current ${materialLabel(kind).toLowerCase()} with a new version?`)) return;
    busy(b, true, "Starting…");
    try { await api(`/api/cases/${c.id}/materials`, { method: "POST", json: { kinds: [kind], replace } }); await drawMaterials(c, pane, show); }
    catch (e) { toast(e.message, true); busy(b, false); }
  }));
  stopPoll();
  if (MATERIALS.some(([k]) => working(all[k]))) pollMaterials(c, pane, show, all, nav);
}

// Redraw only when something has changed, so that an open card or brief stays as it is.
function pollMaterials(c, pane, show, before, nav) {
  const mark = (all) => MATERIALS.map(([k]) => all[k] && [all[k].status, all[k].notice, all[k].updated_at].join()).join("|");
  schedulePoll(async () => {
    const now = await api(`/api/cases/${c.id}/materials`).catch(() => null);
    if (nav !== state.nav || !pane.isConnected) return;
    if (now && mark(now) !== mark(before)) drawMaterials(c, pane, show).catch(() => pollMaterials(c, pane, show, before, nav));
    else pollMaterials(c, pane, show, before, nav);
  }, 4000);
}
