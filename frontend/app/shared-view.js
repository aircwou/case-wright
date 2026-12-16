"use strict";

/* ------------------------------------------------------------------ shared (student) view */
// #/s/<token>/<page>: one page at a time on screen, the whole case on paper.
// Progress and the student's own notes stay in this browser; nothing is sent to the server.
function remember(key, value) {
  try {
    if (value !== undefined) localStorage.setItem(key, JSON.stringify(value));
    return JSON.parse(localStorage.getItem(key)) || {};
  } catch { return value || {}; } // storage blocked: it lasts until the page is closed
}

async function viewShared(token, page) {
  if (state.student?.token !== token || !$(".student")) {
    const nav = state.nav;
    let s;
    try { s = await api("/api/shared/" + encodeURIComponent(token)); }
    catch (e) {
      if (nav !== state.nav) return;
      state.student = null;
      app.innerHTML = `<div class="student"><div class="card narrow s-gone"><h1>This link isn't working</h1><p>${esc(e.message)}</p><p class="muted">Ask your instructor to send you the link again. They may have turned it off.</p></div></div>`;
      return;
    }
    if (nav !== state.nav) return;
    drawShared(token, s);
  }
  showSharedPage(page);
}

const ANSWERS = [["choice", "What would you decide?"], ["why", "Why? Use facts and figures from the case"], ["risk", "What could go wrong, and what would you do then?"]];

function drawShared(token, s) {
  const n = s.narrative || {}, ex = s.exhibits || {}, tn = s.teaching_note;
  const sections = n.sections || [], exhibits = ex.exhibits || [], people = ex.stakeholders || [];
  const words = [n.opening, ...sections.map((x) => x.body), n.closing].join(" ").split(/\s+/).filter(Boolean).length;
  const key = "casewright:" + token;
  const saved = { seen: [], known: [], answers: {}, ...remember(key) };
  const save = () => remember(key, saved);
  const firstVisit = !saved.privacySeen;
  saved.privacySeen = true; save(); // the note is open the first time and folded away afterwards

  const pages = [
    ["start", "Overview", ""],
    ["case", "Case", `Read the story. About ${Math.max(1, Math.round(words / 200))} min.`,
      `${sections.length > 1 ? `<nav class="chips jump no-print" aria-label="On this page">${sections.map((x, i) => `<button class="chip" data-jump="${i}">${esc(x.heading)}</button>`).join("")}<button class="chip" data-jump="end">The Decision</button></nav>` : ""}
       ${para(n.opening)}${sections.map((x, i) => `<h2 id="sec-${i}">${esc(x.heading)}</h2>${para(x.body)}`).join("")}<h2 id="sec-end">The Decision</h2>${para(n.closing)}`],
    exhibits.length && ["exhibits", "Exhibits", "The numbers. Select a column heading to sort.",
      exhibits.map((e, i) => `<h2>Exhibit ${i + 1}: ${esc(e.title)}</h2><div class="table-wrap tall" tabindex="0" role="region" aria-label="Exhibit ${i + 1}, scrolls sideways if it is wide"><table class="ex"><caption class="sr-only">Exhibit ${i + 1}: ${esc(e.title)}</caption><thead><tr>${(e.columns || []).map((h, j) => `<th scope="col"${numericCol(e, j) ? ` class="num"` : ""}><button class="sort" type="button" data-sort><span>${esc(h)}</span>${icon("arrow-up-down", "sm s-both")}${icon("arrow-up", "sm s-asc")}${icon("arrow-down", "sm s-desc")}</button></th>`).join("")}</tr></thead><tbody>${(e.rows || []).map((r) => `<tr>${(e.columns || []).map((_, j) => `<td${numericCol(e, j) ? ` class="num"` : ""}>${esc(r[j] ?? "")}</td>`).join("")}</tr>`).join("")}</tbody></table></div>${e.note ? `<div class="ex-note">Note: ${esc(e.note)}</div>` : ""}<div class="ex-note">Source: ${esc(e.source)}</div>`).join("")],
    people.length && ["people", "Stakeholders", "Who is affected. Open each one to hear their side.",
      `<h2>Exhibit ${exhibits.length + 1}: Stakeholder perspectives</h2>${people.map((x) => `<details class="stake-card"><summary>${esc(x.name)} <span class="muted small">${esc(x.role)}</span></summary><p>${esc(x.interests)}</p><p class="quote">${esc(x.quote)}</p></details>`).join("")}`],
    s.infographic && ["infographic", "Infographic", "The case at a glance.",
      `<h2>Infographic</h2><div id="sharedInfographic">${(s.infographic.panels || []).map((p) => `<h3>${esc(p.title)}</h3><ul>${(p.items || []).map((x) => `<li><b>${esc(x.label)}</b> ${esc([x.value, x.detail].filter(Boolean).join(": "))}</li>`).join("")}</ul>`).join("")}</div>`],
    s.cards && ["cards", "Study cards", "Test yourself and mark what you know.", `<h2>Study cards</h2><div id="sharedCards"></div>`],
    ["decide", "Your decision", "Take a position before class.",
      `<div class="no-print"><h2>Your decision</h2><p class="muted">Saved only in this browser, never sent to your instructor. Copy it to bring it to class.</p>
       ${ANSWERS.map(([k, label]) => `<div class="field"><label for="a_${k}">${label}</label><textarea id="a_${k}" data-answer="${k}" rows="4">${esc(saved.answers[k] || "")}</textarea></div>`).join("")}
       <div class="actions"><button class="btn small" id="copyAnswer">${icon("copy")} Copy my answer</button></div></div>`],
    tn && ["note", "Teaching note", "For instructors.", sharedTeachingNote(tn)],
  ].filter(Boolean);
  const privacy = `Your progress, your study-card marks and your decision notes are saved only in this browser. They are never sent to your instructor or to Casewright.`;
  pages[0][3] = `<h2 class="no-print">How to work through this case</h2>
    <ol class="s-cards no-print">${pages.slice(1).map(([k, title, about]) => `<li><a href="#/s/${esc(token)}/${k}" data-p="${k}"><b>${title}</b>${icon("check-circle", "seen-ic")}<span class="muted small">${about}</span></a></li>`).join("")}</ol>
    ${firstVisit ? `<div class="s-privacy no-print" role="note">${icon("lock")}<p><b>Your notes stay with you.</b> ${privacy}</p></div>`
      : `<details class="s-privacy no-print"><summary>${icon("lock")} Privacy: what stays on this device</summary><p>${privacy}</p></details>`}`;

  state.student = { token, saved, save, pages, infographic: s.infographic };
  app.innerHTML = `<div class="student" data-page="start">
    <header class="s-head">
      <div class="s-brand no-print"><span class="logo" aria-hidden="true">C</span><span>Casewright</span></div>
      <h1>${esc(s.blueprint?.title || s.title)}</h1>${s.blueprint?.subtitle ? `<p class="s-sub">${esc(s.blueprint.subtitle)}</p>` : ""}
    </header>
    <div class="s-top no-print">
      <div class="s-meta"><p class="small muted s-count" role="status"></p>
        <div class="progress s-meter" role="progressbar" aria-label="Pages visited" aria-valuemin="0" aria-valuemax="100"><div class="s-bar"></div></div></div>
      <nav class="tabs s-nav" aria-label="Case pages">${pages.map(([k, title]) => `<a href="#/s/${esc(token)}/${k}" data-p="${k}">${title}${icon("check-circle", "sm seen-ic")}</a>`).join("")}</nav>
    </div>
    <div class="doc s-doc">
      <div class="disclaimer">Prepared by ${esc(s.author)}${s.institution ? ", " + esc(s.institution) : ""}. This case was developed solely as the basis for class discussion.</div>
      ${pages.map(([k, , , body]) => `<section class="s-page" data-p="${k}">${body}</section>`).join("")}
    </div>
    <nav class="pager no-print" aria-label="Previous and next page"></nav>
    <p class="s-foot no-print muted small"><button class="linkbtn" id="printShared" type="button">${icon("printer", "sm")} Print or save the whole case as PDF</button> &middot; Made with Casewright</p></div>`;

  if (s.cards) cardViewer($("#sharedCards"), s.cards, { known: saved.known, save });
  $$("[data-answer]").forEach((t) => (t.oninput = () => { saved.answers[t.dataset.answer] = t.value; save(); }));
  $$("[data-sort]").forEach((b) => (b.onclick = () => sortTable(b.closest("th"))));
  $$("[data-jump]").forEach((b) => (b.onclick = () => $("#sec-" + b.dataset.jump).scrollIntoView({ behavior: reduceMotion() ? "auto" : "smooth" })));
  $("#copyAnswer").onclick = async () => {
    const text = ANSWERS.map(([k, label]) => `${label}\n${saved.answers[k] || "-"}`).join("\n\n");
    try { await navigator.clipboard.writeText(text); toast("Copied."); }
    catch { toast("Couldn't copy. Select the text and copy it yourself.", true); }
  };
  $("#printShared").onclick = () => window.print();
}

function showSharedPage(page) {
  const { token, saved, save, pages, infographic: drawing } = state.student;
  const i = Math.max(0, pages.findIndex(([k]) => k === page)), key = pages[i][0];
  if (!saved.seen.includes(key)) { saved.seen.push(key); save(); }
  const seen = pages.filter(([k]) => saved.seen.includes(k)).length;
  $$(".s-page").forEach((el) => el.classList.toggle("on", el.dataset.p === key));
  $$(".s-nav a, .s-cards a").forEach((a) => {
    a.classList.toggle("on", a.dataset.p === key);
    a.classList.toggle("seen", saved.seen.includes(a.dataset.p));
    if (a.dataset.p === key) a.setAttribute("aria-current", "page"); else a.removeAttribute("aria-current");
  });
  showTab($(".s-nav a.on"));
  $(".student").dataset.page = key;
  const pct = Math.round((seen / pages.length) * 100);
  $(".s-bar").style.width = pct + "%";
  $(".s-meter").setAttribute?.("aria-valuenow", String(pct));
  $(".s-count").textContent = `Page ${i + 1} of ${pages.length} · ${seen} visited`;
  const link = (p, cls, dir, inner) => (p ? `<a class="btn ${cls} pg" href="#/s/${esc(token)}/${p[0]}">${inner(`<span class="pg-text"><small>${dir}</small><b>${esc(p[1])}</b></span>`)}</a>` : "<span></span>");
  $(".pager").innerHTML = link(pages[i - 1], "ghost", "Previous", (t) => icon("arrow-left") + t) + link(pages[i + 1], "", "Next", (t) => t + icon("arrow-right"));
  // Drawn when first opened: the drawing library cannot measure text on a hidden page.
  if (key === "infographic" && !state.student.drawn) {
    state.student.drawn = true;
    infographic($("#sharedInfographic"), drawing).catch((e) => toast(e.message, true));
  }
}

// Ascending, descending, then the order the author chose. The arrow icons follow aria-sort in CSS.
function sortTable(th) {
  const body = th.closest("table").tBodies[0], col = th.cellIndex;
  body.original ||= [...body.rows];
  const next = { ascending: "descending", descending: "none" }[th.getAttribute("aria-sort")] || "ascending";
  $$("th", th.parentElement).forEach((h) => h.removeAttribute("aria-sort"));
  const text = (r) => r.cells[col].textContent, num = (r) => parseFloat(text(r).replace(/[^\d.-]/g, ""));
  const order = (a, b) => (Number.isNaN(num(a)) || Number.isNaN(num(b)) ? text(a).localeCompare(text(b), undefined, { numeric: true }) : num(a) - num(b));
  const rows = [...body.original];
  if (next !== "none") { th.setAttribute("aria-sort", next); rows.sort((a, b) => (next === "ascending" ? order(a, b) : order(b, a))); }
  body.append(...rows);
  announce(next === "none" ? "Original order" : `Sorted ${next}: ${String(th.textContent || "").trim()}`);
}

// The same parts as the Word export of the teaching note.
function sharedTeachingNote(tn) {
  const list = (a, tag = "ul") => ((a || []).length ? `<${tag}>${a.map((x) => `<li>${esc(x)}</li>`).join("")}</${tag}>` : "");
  const section = (title, body) => (body ? `<h2>${title}</h2>${body}` : "");
  const text = (t) => (t ? para(t) : "");
  return `<h2 class="doc-title" style="margin-top:2em">Teaching note</h2>
    ${section("Synopsis", text(tn.synopsis))}
    ${section("Audience and positioning", text(tn.audience))}
    ${section("Learning objectives", list(tn.learning_objectives))}
    ${section("Assignment questions", list(tn.assignment_questions, "ol"))}
    ${section("Suggested pre-reading", list(tn.pre_reading))}
    ${section("Session plan", (tn.session_plan || []).map((x) => `<h3>${esc(x.segment)} (${esc(x.minutes)} min)</h3>${list(x.questions)}${text(x.instructor_notes)}`).join(""))}
    ${section("Analysis and model answers", (tn.analysis || []).map((a) => `<h3>${esc(a.question)}</h3>${text(a.model_answer)}`).join(""))}
    ${section("Quantitative walkthrough", text(tn.quantitative_walkthrough))}
    ${section("Board plan", text(tn.board_plan))}
    ${section("Epilogue", text(tn.epilogue))}
    ${section("Assessment rubric", (tn.rubric || []).length ? `<div class="table-wrap" tabindex="0" role="region" aria-label="Assessment rubric, scrolls sideways if it is wide"><table class="ex rubric"><caption class="sr-only">Assessment rubric</caption><thead><tr><th scope="col">Criterion</th><th scope="col">Excellent</th><th scope="col">Adequate</th><th scope="col">Weak</th></tr></thead><tbody>${tn.rubric.map((r) => `<tr>${["criterion", "excellent", "adequate", "weak"].map((k) => `<td>${esc(r[k])}</td>`).join("")}</tr>`).join("")}</tbody></table></div>` : "")}`;
}
const para = (t) => String(t || "").split(/\n\n+/).map((x) => `<p>${esc(x)}</p>`).join("");
