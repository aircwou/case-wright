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
// Drawn with AntV Infographic (frontend/vendor, MIT), loaded only when an infographic is opened.
// The library's boxes have a fixed height and long text spills over: every text panel uses one card whose
// height can be set, tall enough for the longest text materials.panels() lets through.
const CARD = { template: "list-grid-badge-card", design: { item: { type: "badge-card", width: 260, height: 150 } } };
const IG_FONT = "Poppins, Arial, sans-serif";
let igLibrary = null;
function loadInfographicLibrary() {
  igLibrary = igLibrary || new Promise((resolve, reject) => {
    const s = document.createElement("script");
    s.src = "/static/vendor/infographic.min.js";
    s.onload = () => {
      // The library's own web fonts live on another company's server: use this site's font instead.
      AntVInfographic.getFonts().forEach((f) => (f.fontWeight = {}));
      AntVInfographic.setDefaultFont(IG_FONT);
      resolve(AntVInfographic);
    };
    s.onerror = () => { s.remove(); igLibrary = null; reject(new Error("The drawing tool could not be loaded. Please try again.")); };
    document.head.appendChild(s);
  });
  return igLibrary;
}

// The same words as the picture, for screen readers and in case it cannot be drawn.
const panelList = (p) => `<ul>${p.items.map((x) => `<li><b>${esc(x.label)}</b> ${esc([x.value, x.detail].filter(Boolean).join(": "))}</li>`).join("")}</ul>`;

async function infographic(box, m) {
  box.innerHTML = `<div class="ig"><p class="ig-title">${esc(m.title)}</p><p class="ig-takeaway">${esc(m.takeaway)}</p>
    ${m.panels.map((p) => `<section class="ig-panel"><div class="case-head"><h3>${esc(p.title)}</h3>
      <button class="btn ghost small no-print" hidden>Save image</button></div>
      <div class="ig-art" aria-hidden="true"></div><div class="ig-text">${panelList(p)}</div></section>`).join("")}</div>`;
  const lib = await loadInfographicLibrary();
  $$(".ig-panel", box).forEach((section, i) => {
    const panel = m.panels[i], chart = panel.type === "chart", art = $(".ig-art", section);
    if (chart) art.style.maxWidth = "760px";
    try {
      // Data is passed as an object, never as the library's text syntax, and without icons or images.
      const drawing = new lib.Infographic({ container: art, width: "100%" });
      drawing.render({ ...(chart ? { template: "chart-bar-plain-text" } : CARD), themeConfig: { base: { text: { "font-family": IG_FONT } }, item: { desc: { "font-size": 13 } } },
        data: { items: panel.items.map((x) => chart ? { label: x.label, value: Number(x.value) }
          : panel.type === "figures" ? { label: x.value, desc: [x.label, x.detail].filter(Boolean).join(". ") }  // the number heads its card
          : { label: x.label, desc: x.detail }) } });
      if (!art.querySelector("svg")) return;
      $(".ig-text", section).classList.add("sr-only");
      const button = $("button", section);
      button.hidden = false;
      button.onclick = async () => {
        try {
          const a = document.createElement("a");
          a.href = await drawing.toDataURL({ type: "png", dpr: 3 });
          a.download = `${panel.title.replace(/[^\p{L}\p{N}]+/gu, "-") || "infographic"}.png`;
          a.click();
        } catch { toast("The image could not be made. Use Print instead.", true); }
      };
    } catch (e) { console.error(e); art.remove(); }  // the list stays
  });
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
