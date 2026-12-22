"use strict";

/* ------------------------------------------------------------------ home */
// A fit score as a labelled meter: the number is always written out, never only a bar or a colour.
const meter = (label, value, what = "") => {
  const v = Math.max(0, Math.min(100, Math.round(Number(value) || 0)));
  return `<span class="meter-wrap"><span class="meter-text">${esc(label)} <b class="tnum">${v}/100</b></span><span class="meter" role="meter" aria-valuemin="0" aria-valuemax="100" aria-valuenow="${v}" aria-label="${esc(label)} ${v} out of 100${what ? ", " + esc(what) : ""}"><span class="meter-fill${v >= 75 ? " hi" : ""}" style="width:${v}%"></span></span></span>`;
};

const GAME_LABEL = { live: "Playing now", lobby: "Open: students can join", setup: "Ready to review" };

async function viewHome() {
  const nav = state.nav, uid = state.me.id;
  const hideList = !!store.get("checklist:" + uid);
  // The Arena list is a bonus: if it fails the section is simply left out.
  const [cases, events, games] = await Promise.all([api("/api/cases"), api("/api/events?status=new"), api("/api/arena/sessions").catch(() => null)]);
  if (!hideList && state.watchCount == null) state.watchCount = (await api("/api/watchlists").catch(() => [])).length;
  if (nav !== state.nav) return;
  const first = state.me.name.split(" ").filter((w) => !/^(prof|dr|mr|ms|mrs)\.?$/i.test(w))[0] || state.me.name;
  const doing = cases.filter((c) => c.status === "running" || c.status === "queued" || c.status === "failed").slice(0, 3);
  const today = (games || []).filter((g) => g.status === "live" || g.status === "lobby" || g.status === "setup").slice(0, 3);
  const top = [...events].sort((a, b) => (b.score || 0) - (a.score || 0)).slice(0, 3);
  const tasks = [
    ["Create your first case", "Paste a news link or upload a file.", "#/new", "Create a case", cases.length > 0],
    ["Try Case Arena", "Turn a finished case into a live class game.", "#/arena", "Open Case Arena", !!(games && games.length) || !!store.get("seen:arena")],
    ["Review a case and mark it reviewed", "Read the quality check, then press \u201cI have reviewed it\u201d.", cases.find((c) => c.status === "ready") ? "#/case/" + cases.find((c) => c.status === "ready").id + "/quality" : "#/new", "Open a case", cases.some((c) => c.reviewed_at)],
    ["Share a case with students", "Turn on the student link and preview what students see.", cases.find((c) => c.status === "ready") ? "#/case/" + cases.find((c) => c.status === "ready").id : "#/new", "Open a case", cases.some((c) => c.share_url)],
    ["Choose topics for case ideas", "Tell Casewright which industries you teach.", "#/monitor", "Set up topics", (state.watchCount || 0) > 0],
  ];
  const showList = !hideList && !tasks.every((t) => t[4]);
  if (!hideList && !showList) store.set("checklist:" + uid, true);

  const sig = JSON.stringify([first, cases.map((c) => [c.id, c.title, c.status, c.progress, c.stage, c.notice, c.updated_at]), top.map((e) => [e.id, e.score]), today.map((g) => [g.id, g.status, g.players]), games === null, showList, tasks.map((t) => t[4])]);
  if (sig !== state.homeSig) {
    state.homeSig = sig;
    app.innerHTML = `${hero(`Hello, ${esc(first)}`, { sub: "Pick up where you left off, or start something new.", after: `<div class="hero-actions"><a class="btn" href="#/new">${icon("plus")} New case</a></div>` })}
      ${showList ? `<section class="card checklist" aria-labelledby="h-start"><div class="case-head"><h2 id="h-start">Get started <span class="muted small">${tasks.filter((t) => t[4]).length} of ${tasks.length} done</span></h2><button type="button" class="btn quiet small" id="hideList">Hide this</button></div>
        <ol class="checklist-items">${tasks.map(([t, d, href, cta, done]) => `<li class="${done ? "done" : ""}">${icon(done ? "check-circle" : "circle")}<div><b>${t}</b>${done ? `<span class="sr-only"> (done)</span>` : ""}<div class="small muted">${d}</div></div>${done ? "" : `<a class="btn ghost small" href="${href}">${cta}</a>`}</li>`).join("")}</ol></section>` : ""}
      ${doing.length ? `<section class="home-sec" aria-labelledby="h-cont"><h2 id="h-cont">Continue</h2><div class="cont-grid">${doing.map(continueCard).join("")}</div></section>` : ""}
      <div class="home-grid">
        ${games === null ? "" : `<section class="card" aria-labelledby="h-class"><div class="case-head"><h2 id="h-class">Today in class</h2><a href="#/arena">All games</a></div>
          ${today.length ? `<ul class="plain-list">${today.map((g) => `<li><div><a href="#/arena/${g.id}"><b>${esc(g.case_title || g.title)}</b></a><div class="small muted">${g.status === "lobby" || g.status === "live" ? `<span class="live-dot" aria-hidden="true"></span> ` : ""}${GAME_LABEL[g.status]}${g.status === "live" || g.status === "lobby" ? ` · code <b>${esc(g.code)}</b> · ${g.players} joined` : ""}</div></div>
            <a class="btn ghost small" href="#/arena/${g.id}">${g.status === "setup" ? "Review and open" : "Open"}</a></li>`).join("")}</ul>`
            : `<p class="muted">No game is open right now. Open a finished case and choose <b>Run in Arena</b> to start one.</p>`}</section>`}
        <section class="card" aria-labelledby="h-ideas"><div class="case-head"><h2 id="h-ideas">New case ideas</h2><a href="#/monitor">${top.length ? "See all " + events.length : "Set up"}</a></div>
          ${top.length ? `<ul class="plain-list">${top.map((e) => `<li><div><a href="#/monitor"><b>${esc(e.title)}</b></a><div class="small muted">${esc(e.source || "")}</div>${meter("Fit", e.score)}</div>
            <button type="button" class="btn ghost small" data-draft="${esc(e.id)}">Write this case</button></li>`).join("")}</ul>`
            : `<p class="muted">No new ideas yet. Tell Casewright which topics you teach and it checks the news for you every ${state.status.scan_hours || 6} hours.</p>`}</section>
      </div>
      <section class="card" aria-labelledby="h-recent"><div class="case-head"><h2 id="h-recent">Recent cases</h2><a href="#/cases">View all</a></div>
        ${cases.length ? cases.slice(0, 5).map((c) => caseRow(c)).join("") : `<div class="empty">${icon("file-text")}<h3>No cases yet</h3><p>Write your first case from a news link, a file or your own idea. It takes a few minutes.</p><a class="btn" href="#/new">Create your first case</a><a href="#/help/quick-start">Read the 3-minute guide</a></div>`}
      </section>`;
    const hide = $("#hideList");
    if (hide) hide.onclick = () => { store.set("checklist:" + uid, true); state.homeSig = null; viewHome(); };
    $$("[data-draft]").forEach((b) => (b.onclick = () => draftEvent(b)));
  }
  stopPoll();
  if (cases.some((c) => c.status === "running" || c.status === "queued")) refreshHome(nav);
}

function refreshHome(nav) {
  schedulePoll(() => viewHome().catch(() => { if (nav === state.nav) refreshHome(nav); }), 5000);
}

// A case idea becomes a case in one step; used on Home and on Case ideas.
async function draftEvent(b) {
  busy(b, true, "Starting…");
  try { const r = await api(`/api/events/${b.dataset.draft}/draft`, { method: "POST", json: { context: {} } }); location.hash = "#/case/" + r.id; }
  catch (e) { toast(e.message, true); busy(b, false); }
}

// What a case is doing, in words and with an icon, never colour alone.
const STATUS_LABEL = { ready: "Ready", running: "Writing", queued: "Waiting to start", failed: "Didn't finish" };
const STATUS_ICON = { ready: "check-circle", running: "refresh", queued: "clock", failed: "alert-triangle" };
const statusPill = (c) => `<span class="pill ${esc(c.status)}">${icon(STATUS_ICON[c.status] || "info")}${esc(STATUS_LABEL[c.status] || c.status)}${c.status === "running" ? ` <span class="tnum">${Number(c.progress) || 0}%</span>` : ""}</span>`;

function continueCard(c) {
  const busyNow = c.status === "running" || c.status === "queued", pct = Number(c.progress) || 0;
  return `<article class="card cont"><div class="cont-top"><a class="cont-title" href="#/case/${esc(c.id)}">${esc(c.title)}</a>${statusPill(c)}</div>
    ${busyNow ? `<div class="progress" role="progressbar" aria-valuemin="0" aria-valuemax="100" aria-valuenow="${pct}" aria-label="Writing progress"><div style="width:${pct}%"></div></div>
      <p class="small muted">${esc(c.stage || "Starting")}${c.notice ? " · " + esc(localTimes(c.notice)) : ""}</p><p class="small muted">You can leave this page. We'll tell you when it's ready.</p>
      <a class="btn ghost small" href="#/case/${esc(c.id)}">See progress</a>`
      : `<p class="small">${esc(friendlyError(c.error))}</p><a class="btn small" href="#/case/${esc(c.id)}">Open and try again</a>`}</article>`;
}

function caseRow(c, { menu = false } = {}) {
  const ctx = c.context || {};
  const meta = [ctx.industry, ctx.function, ctx.geography].filter(Boolean).join(" · ");
  return `<div class="case-item"><div><a href="#/case/${esc(c.id)}">${esc(c.title)}</a>
    <div class="small muted">${esc(meta)}${meta ? " · " : ""}updated ${when(c.updated_at)}</div>
    ${c.notice && (c.status === "queued" || c.status === "running") ? `<div class="small muted">${esc(localTimes(c.notice))}</div>` : ""}</div>
    ${c.share_url ? `<span class="chip shared" title="Students can open this case with the link">${icon("share", "sm")} Shared</span>` : ""}${statusPill(c)}${menu ? rowMenu(c) : ""}</div>`;
}

// The "..." menu at the end of a row. One handler for every menu on the page, set up below.
function rowMenu(c) {
  return `<div class="row-menu"><button type="button" class="btn quiet small icon-only" data-menu aria-haspopup="true" aria-expanded="false" aria-label="More actions for ${esc(c.title)}">${icon("more-horizontal")}</button>
    <div class="row-menu-pop" hidden><a class="menu-item" href="#/case/${esc(c.id)}">${icon("file-text")}Open</a>
      ${c.status === "ready" ? `<a class="menu-item" href="#/case/${esc(c.id)}/arena">${icon("trophy")}Run in Arena</a>` : ""}
      <button type="button" class="menu-item danger" data-del-case="${esc(c.id)}">${icon("trash")}Delete…</button></div></div>`;
}
function closeRowMenus(except) {
  $$(".row-menu-pop").forEach((p) => { if (p !== except && !p.hidden) { p.hidden = true; p.previousElementSibling?.setAttribute("aria-expanded", "false"); } });
}
document.addEventListener("click", (e) => {
  const b = e.target.closest?.("[data-menu]");
  if (b) { const pop = b.nextElementSibling, open = pop.hidden; closeRowMenus(pop); pop.hidden = !open; b.setAttribute("aria-expanded", String(open)); return; }
  closeRowMenus();
});
document.addEventListener("keydown", (e) => {
  if (e.key !== "Escape") return;
  const open = $$(".row-menu-pop").find((p) => !p.hidden);
  if (open) { const btn = open.previousElementSibling; closeRowMenus(); btn?.focus?.(); }
});

async function viewCases() {
  const cases = await api("/api/cases");
  const f = (state.casesUI ||= { q: "", status: "all", sort: "new" });
  app.innerHTML = `${hero("My cases", { sub: cases.length ? `${cases.length} case${cases.length === 1 ? "" : "s"}` : "", after: `<div class="hero-actions"><a class="btn" href="#/new">${icon("plus")} New case</a></div>` })}
    ${cases.length ? `<div class="card"><div class="filters">
        <div class="field grow"><label for="q" class="sr-only">Search your cases</label><input type="search" id="q" placeholder="Search by title, industry or topic" value="${esc(f.q)}" autocomplete="off"></div>
        <div class="field"><label for="fs" class="sr-only">Show</label><select id="fs"><option value="all">All cases</option><option value="ready">Ready</option><option value="busy">Being written</option><option value="failed">Didn't finish</option></select></div>
        <div class="field"><label for="so" class="sr-only">Sort by</label><select id="so"><option value="new">Newest first</option><option value="old">Oldest first</option><option value="title">Title A to Z</option></select></div>
      </div><p class="small muted" id="count" role="status"></p><div id="list"></div></div>`
      : `<div class="card"><div class="empty">${icon("file-text")}<h3>No cases yet</h3><p>Your cases will appear here. Start with a news link, a file or your own idea.</p><a class="btn" href="#/new">Create your first case</a></div></div>`}`;
  if (!cases.length) return;
  $("#fs").value = f.status; $("#so").value = f.sort;
  const draw = () => {
    f.q = $("#q").value; f.status = $("#fs").value; f.sort = $("#so").value;
    const q = f.q.trim().toLowerCase();
    const ok = (c) => (f.status === "all" || (f.status === "busy" ? c.status === "running" || c.status === "queued" : c.status === f.status)) && (c.title + " " + JSON.stringify(c.context || {})).toLowerCase().includes(q);
    const shown = cases.filter(ok).sort((a, b) => (f.sort === "title" ? String(a.title).localeCompare(String(b.title)) : f.sort === "old" ? a.updated_at - b.updated_at : b.updated_at - a.updated_at));
    $("#count").textContent = shown.length === cases.length ? `Showing all ${cases.length}.` : `Showing ${shown.length} of ${cases.length}.`;
    $("#list").innerHTML = shown.map((c) => caseRow(c, { menu: true })).join("")
      || `<div class="empty">${icon("search")}<h3>No cases match</h3><p>Try a different word, or show all cases.</p><button type="button" class="btn ghost" id="clear">Clear search and filters</button></div>`;
    if ($("#clear")) $("#clear").onclick = () => { $("#q").value = ""; $("#fs").value = "all"; draw(); $("#q").focus(); };
    $$("[data-del-case]").forEach((b) => (b.onclick = async () => {
      const c = cases.find((x) => x.id === b.dataset.delCase);
      closeRowMenus();
      if (!(await ask(`"${c.title}" and its study materials will be deleted for good.`, { title: "Delete this case?", confirmLabel: "Delete case" }))) return;
      await api("/api/cases/" + c.id, { method: "DELETE" });
      cases.splice(cases.indexOf(c), 1); toast("Case deleted."); viewCases();
    }));
  };
  $("#q").oninput = draw; $("#fs").onchange = draw; $("#so").onchange = draw; draw();
}
