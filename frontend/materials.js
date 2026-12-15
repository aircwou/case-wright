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
// Keyboard: Space (or Enter) on the card shows or hides the answer, the left and right arrows change card.
// `mine` (student pages only) keeps which cards the reader has marked as known.
function cardViewer(box, cards, mine) {
  const types = [...new Set(cards.map((c) => c.type))];
  box.innerHTML = `<div class="fc no-print">
      <div class="fc-top"><select class="f-type" aria-label="Type of card"><option value="">All cards</option>${types.map((t) => `<option value="${esc(t)}">${esc(words(t))}</option>`).join("")}</select>
        <span class="small muted f-count" aria-live="polite"></span></div>
      <div class="progress fc-prog" role="progressbar" aria-label="Position in the deck" aria-valuemin="0" aria-valuemax="100"><div class="f-bar"></div></div>
      <div class="flash" tabindex="0" role="group" aria-roledescription="flashcard" aria-label="Flashcard" aria-live="polite"></div>
      <p class="small muted fc-keys">Keyboard: <kbd>Space</kbd> shows the answer, <kbd>\u2190</kbd> <kbd>\u2192</kbd> change card.</p>
      <div class="actions fc-actions"><button class="btn ghost small f-prev" type="button">${icon("arrow-left")} Previous</button><button class="btn small f-flip" type="button"></button><button class="btn ghost small f-next" type="button">Next ${icon("arrow-right")}</button>${mine ? `<button class="btn ghost small f-know" type="button"></button>` : ""}</div>
    </div>
    <div class="print-only">${cards.map((c) => `<div class="stake">${cardFace(c, true)}</div>`).join("")}</div>`;
  let shown = cards, i = 0, open = false;
  const draw = () => {
    $(".flash", box).innerHTML = cardFace(shown[i], open);
    $(".f-flip", box).innerHTML = `${icon("refresh")} ${open ? "Hide answer" : "Show answer"}`;
    const pct = Math.round(((i + 1) / shown.length) * 100);
    $(".f-bar", box).style.width = pct + "%";
    $(".fc-prog", box).setAttribute?.("aria-valuenow", String(pct));
    $(".f-count", box).textContent = `Card ${i + 1} of ${shown.length}`;
    if (!mine) return;
    const known = mine.known.includes(shown[i].front);
    $(".f-know", box).innerHTML = known ? `${icon("check-circle")} Known` : `${icon("circle")} I know this`;
    $(".f-know", box).setAttribute("aria-pressed", String(known));
    $(".f-count", box).textContent += ` \u00b7 ${cards.filter((c) => mine.known.includes(c.front)).length} of ${cards.length} known`;
  };
  const move = (by) => { i = (i + by + shown.length) % shown.length; open = false; draw(); };
  const flip = () => { open = !open; draw(); };
  $(".f-prev", box).onclick = () => move(-1);
  $(".f-next", box).onclick = () => move(1);
  $(".f-flip", box).onclick = flip;
  if (mine) $(".f-know", box).onclick = () => {
    const at = mine.known.indexOf(shown[i].front);
    if (at < 0) mine.known.push(shown[i].front); else mine.known.splice(at, 1);
    mine.save(); draw();
  };
  box.onkeydown = (e) => {
    const t = e.target;
    if (/^(SELECT|INPUT|TEXTAREA)$/.test(t.tagName) || e.ctrlKey || e.metaKey || e.altKey) return;
    if (e.key === "ArrowLeft" || e.key === "ArrowRight") { e.preventDefault(); move(e.key === "ArrowLeft" ? -1 : 1); }
    else if ((e.key === " " || e.key === "Enter") && t.classList?.contains("flash")) { e.preventDefault(); flip(); } // on a button, Space already presses it
  };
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
    <h3>Evaluation criteria</h3><div class="table-wrap" tabindex="0" role="region" aria-label="Evaluation criteria, scrolls sideways if it is wide"><table class="ex"><thead><tr><th>Criterion</th><th>Excellent</th><th>Adequate</th><th>Weak</th></tr></thead><tbody>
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

// The same content as plain text, for anyone who cannot or would rather not read the drawing.
const igText = (m) => `<details class="ig-text no-print"><summary>Read this infographic as text</summary><h3>${esc(m.title)}</h3>${m.panels.map((p, i) => `<h4>${i + 1}. ${esc(p.title)}</h4><ul>${p.items.map((x) => `<li><b>${esc(x.label)}</b>${x.value ? ": " + esc(x.value) : ""}${x.detail ? " (" + esc(x.detail) + ")" : ""}</li>`).join("")}</ul>`).join("")}<p><b>The decision:</b> ${esc(m.takeaway)}</p></details>`;

async function infographic(box, m) {
  box.innerHTML = `<article class="ig" aria-label="Infographic: ${esc(m.title)}">
    <header class="ig-head"><span class="ig-kicker">Case at a glance</span><h2 class="ig-title">${esc(m.title)}</h2></header>
    <div class="ig-grid">${m.panels.map((p, i) => `<section class="ig-panel ig-p-${esc(p.type)} ig-c${i % 5}">
      <h3><span class="ig-no" aria-hidden="true">${i + 1}</span>${igIcon(p.type)}<span>${esc(p.title)}</span></h3>
      ${(IG_BODY[p.type] || igFigures)(p.items)}</section>`).join("")}</div>
    <footer class="ig-foot"><span class="ig-kicker">The decision</span><p>${esc(m.takeaway)}</p></footer>
    <p class="ig-actions no-print"><button class="btn ghost small" type="button">${icon("printer")} Print or save as PDF</button></p></article>${igText(m)}`;
  $(".ig-actions button", box).onclick = () => window.print();
}

/* ------------------------------------------------------------------ the Study materials page */
// #/materials lists the finished cases; #/materials/<id> shows one case's materials.
const MAT_ICON = { cards: "book-open", roleplay: "users", classroom: "layers", infographic: "bar-chart" };
const matStatus = (kind, text, ic) => `<span class="status" data-status="${kind}">${icon(ic, "sm")}<span>${text}</span></span>`;

async function viewMaterials(cid) {
  const nav = state.nav;
  if (cid) {
    const c = await api(`/api/cases/${cid}`);
    if (nav !== state.nav) return;
    if (c.status !== "ready") { location.hash = "#/case/" + c.id; return; }
    app.innerHTML = `${hero(esc(c.title), { crumbs: [["Study materials", "#/materials"], [c.title]], after: `<div class="toolbar"><a class="btn ghost small" href="#/case/${c.id}">${icon("file-text")} Open the case</a></div>` })}<div id="pane"></div>`;
    return drawMaterials(c, $("#pane"));
  }
  const cases = (await api("/api/cases")).filter((c) => c.status === "ready");
  if (nav !== state.nav) return;
  app.innerHTML = `${hero("Study materials", { sub: "Study cards, role-play, classroom activities and an infographic, made from a finished case." })}${cases.length
    ? `<div class="card"><div class="field"><label for="q">Find a case</label><input type="search" id="q" placeholder="Search your cases\u2026" autocomplete="off"></div><div id="list" aria-live="polite"></div></div>`
    : `<div class="card"><div class="empty">${icon("layers")}<h3>No study materials yet</h3><p>Materials are made from a finished case, and you have none yet.</p><a class="btn" href="#/new">${icon("plus")} Create a case</a></div></div>`}`;
  if (!cases.length) return;
  const row = (c) => `<div class="case-item"><div><a href="#/materials/${c.id}">${esc(c.title)}</a>
    <div class="chips m-made">${c.made.length ? MATERIALS.filter(([k]) => c.made.includes(k)).map(([k, name]) => `<span class="chip">${icon(MAT_ICON[k], "sm")} ${esc(name)}</span>`).join("") : `<span class="muted small">Nothing made yet</span>`}</div></div>
    <a class="btn ghost small" href="#/materials/${c.id}">${c.made.length ? "Open" : "Make"}</a></div>`;
  const draw = () => { const q = $("#q").value.toLowerCase(); const hit = cases.filter((c) => c.title.toLowerCase().includes(q)); $("#list").innerHTML = hit.map(row).join("") || `<p class="muted">No case matches "${esc($("#q").value)}".</p>`; };
  $("#q").oninput = draw; draw();
}

/* ------------------------------------------------------------------ one case's materials (its tab and its page) */
const working = (m) => m && (m.status === "pending" || m.status === "queued" || m.status === "running");

// A line or two that shows what is inside, so the gallery is more than a list of names.
function matPreview(kind, c) {
  const n = (a) => (a || []).length;
  if (kind === "cards") return `${n(c.cards)} cards in ${new Set((c.cards || []).map((x) => x.type)).size} kinds. <em>${esc(String((c.cards || [])[0]?.front || "").slice(0, 90))}</em>`;
  if (kind === "roleplay") return `<b>${esc(c.title || "Role-play")}</b>: ${n(c.roles)} roles, about ${(c.flow || []).reduce((a, f) => a + (Number(f.minutes) || 0), 0)} minutes.`;
  if (kind === "classroom") return `${n(c.activities)} activities, ${n(c.quiz)} quiz questions, ${n(c.reflection_questions)} reflection questions.`;
  if (kind === "infographic") return `<b>${esc(c.title || "Infographic")}</b>: ${n(c.panels)} panels.`;
  return "";
}

async function drawMaterials(c, pane, show) {
  const nav = state.nav;
  const all = await api(`/api/cases/${c.id}/materials`);
  // The professor may have moved to another page or tab (which replaces the pane) while this was loading.
  if (nav !== state.nav || !pane.isConnected) return;
  show = show || MATERIALS.map(([k]) => k).find((k) => all[k]?.content) || "";
  const waiting = MATERIALS.filter(([k]) => working(all[k]));
  pane.innerHTML = `<p class="muted no-print">Optional extras made from this case. Making them never changes the case. Check them before you use them: they are AI-written drafts.</p>
    <div class="m-gallery no-print">${MATERIALS.map(([k, name, about]) => {
      const m = all[k], on = show === k && m?.content;
      const status = !m ? matStatus("neutral", "Not made yet", "circle") : working(m) ? matStatus("running", m.status === "running" ? "Writing\u2026" : "Waiting to start", m.status === "running" ? "refresh" : "clock")
        : m.status === "failed" ? matStatus("failed", "Could not be made", "alert-circle") : matStatus("ready", "Ready", "check-circle");
      const preview = working(m) ? `<div class="m-prev" aria-hidden="true"><span class="skeleton"></span><span class="skeleton"></span><span class="skeleton short"></span></div>`
        : m?.content ? `<p class="m-prev">${matPreview(k, m.content)}</p>` : "";
      return `<article class="card mcard${on ? " on" : ""}"${on ? ` aria-current="true"` : ""}><div class="mc-head"><span class="mc-ic">${icon(MAT_ICON[k])}</span><h2>${name}</h2></div>
        <p class="muted small">${about}</p>${preview}<p>${status}</p>
        ${m?.status === "failed" ? `<p class="small">${esc(m.error)}</p>` : ""}${m?.notice ? `<p class="case-notice small">${esc(localTimes(m.notice))}</p>` : ""}
        ${m?.outdated ? `<p class="case-notice small">The case has changed since these were made.</p>` : ""}
        <div class="toolbar">${m?.content ? `<button class="btn ${on ? "" : "ghost "}small" data-show="${k}" ${on ? `aria-pressed="true"` : ""}>${icon("eye")} ${on ? "Showing" : "View"}</button><a class="btn ghost small" href="/api/cases/${c.id}/export?part=${k}">${icon("download")} Word</a>` : ""}
        ${working(m) ? "" : `<button class="btn ${m?.content ? "ghost " : ""}small" data-make="${k}">${m?.status === "failed" ? "Try again" : m?.content ? "Regenerate" : "Generate"}</button>`}</div></article>`;
    }).join("")}</div>
    ${aiNotice()}
    ${all[show]?.content ? `<div class="doc m-doc"><div class="case-head"><h2 class="doc-title">${materialLabel(show)}</h2><button class="btn ghost small no-print" id="mPrint">${icon("printer")} Print</button></div><div id="mBody"></div></div>`
      : waiting.length ? `<section class="card m-wait no-print" aria-busy="true"><h2>Writing your ${waiting.map(([, name]) => name.toLowerCase()).join(" and ")}</h2>
        <p class="muted">This usually takes a minute or two. You can leave this page: it will be here when you come back.</p>
        <span class="skeleton title"></span><span class="skeleton"></span><span class="skeleton"></span><span class="skeleton short"></span></section>` : ""}`;
  const body = $("#mBody");
  if (body) {
    const content = all[show].content;
    if (show === "cards") cardViewer(body, content.cards);
    else if (show === "infographic") infographic(body, content).catch((e) => toast(e.message, true));
    else body.innerHTML = show === "roleplay" ? rolePlay(content) : classroom(content);
    // Closed sections print as empty, so open them for the printer.
    $("#mPrint").onclick = () => { $$("details", body).forEach((d) => (d.open = true)); window.print(); };
  }
  $$("[data-show]", pane).forEach((b) => (b.onclick = async () => { await drawMaterials(c, pane, b.dataset.show); $("#mBody")?.scrollIntoView?.({ block: "start", behavior: reduceMotion() ? "auto" : "smooth" }); }));
  $$("[data-make]", pane).forEach((b) => (b.onclick = async () => {
    const kind = b.dataset.make, replace = !!all[kind]?.content;
    if (replace && !(await ask(`The current ${materialLabel(kind).toLowerCase()} will be replaced by a new version.`, { title: `Replace the ${materialLabel(kind).toLowerCase()}?`, confirmLabel: "Replace", danger: false }))) return;
    busy(b, true, "Starting\u2026");
    try { await api(`/api/cases/${c.id}/materials`, { method: "POST", json: { kinds: [kind], replace } }); await drawMaterials(c, pane, show); announce(`${materialLabel(kind)} are being written.`); }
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
