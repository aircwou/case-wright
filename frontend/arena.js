/* Case Arena: live team competition from a finished case.
   Views: set-up (#/case/{id}/arena), game plan + host console (#/arena/{sid}), projector (#/arena/{sid}/screen?k=…)
   and the team screen (#/play/{CODE}, no account). Live updates come over a WebSocket that only announces a new
   revision; each view then fetches its own data. If the socket drops we poll, and team answers are kept locally
   until the server confirms them. */
"use strict";

const Arena = (() => {
  let meta = null;
  let live = null; // {ws, poll, sid, onChange, rev, alive, last}
  let tick = null;

  const STATUS = { not_started: "Not started", drafting: "Drafting", submitted: "Submitted", locked: "Locked", waiting: "Waiting" };
  const fmtTime = (t) => (t ? new Date(t * 1000).toLocaleTimeString(undefined, { hour: "2-digit", minute: "2-digit", second: "2-digit" }) : "");
  const mmss = (s) => { s = Math.max(0, Math.ceil(s)); return `${Math.floor(s / 60)}:${String(s % 60).padStart(2, "0")}`; };
  const uid = () => (crypto.randomUUID ? crypto.randomUUID().replace(/-/g, "") : Date.now().toString(36) + Math.random().toString(36).slice(2));

  async function getMeta() { if (!meta) meta = await api("/api/arena/meta"); return meta; }

  /* public (team / projector) requests: never redirect to the sign-in page */
  async function papi(path, opts = {}, token) {
    const o = { ...opts, headers: { ...(opts.headers || {}) } };
    if (token) o.headers["X-Arena-Team"] = token;
    if (o.json !== undefined) { o.body = JSON.stringify(o.json); o.headers["Content-Type"] = "application/json"; delete o.json; }
    // a request caught by a dropped connection can otherwise hang for minutes; give up and let the caller retry
    const ctl = new AbortController(), timer = setTimeout(() => ctl.abort(), 12000);
    o.signal = ctl.signal;
    let r;
    try { r = await fetch(path, o); } finally { clearTimeout(timer); }
    const data = (r.headers.get("content-type") || "").includes("json") ? await r.json() : await r.text();
    if (!r.ok) { const e = new Error((data && data.detail) || "Something went wrong."); e.status = r.status; throw e; }
    return data;
  }

  /* ---------------------------------------------------------------- live connection */
  function stopLive() {
    if (live) { live.closed = true; try { live.ws && live.ws.close(); } catch {} clearInterval(live.poll); }
    live = null; clearInterval(tick); tick = null;
  }
  // Team phones (spread > 0) wait a random 0–spread ms before refreshing, so 100 phones don't all ask at the same
  // instant, and refresh at most once every `gap` ms while the game is busy (e.g. 100 answers arriving at once).
  // The first change after a quiet spell still shows straight away. Console and projector refresh immediately.
  function startLive(sid, query, onChange, indicator, spread = 0, gap = 0) {
    stopLive();
    const L = { sid, rev: null, alive: false, last: Date.now(), closed: false, busy: false, again: false, done: 0 };
    live = L;
    const mark = () => {
      const el = indicator && $(indicator);
      if (!el) return;
      el.className = "conn " + (L.alive ? "on" : "off");
      el.innerHTML = L.alive ? `● Live · updated ${fmtTime(L.last / 1000)}` : `● Reconnecting… · last update ${fmtTime(L.last / 1000)}`;
    };
    const changed = async (rev) => {
      if (rev !== undefined && rev === L.rev) { L.last = Date.now(); mark(); return; }
      L.rev = rev;
      if (L.busy) { L.again = true; return; } // one refresh at a time; changes during it get one more refresh
      L.busy = true;
      try {
        if (spread) await new Promise((r) => setTimeout(r, Math.random() * spread));
        let behind = 0;
        do {
          const wait = L.done + gap - Date.now();
          if (wait > 0) await new Promise((r) => setTimeout(r, wait));
          L.again = false;
          // never wait on one refresh for ever: if it hangs, give up so the next change can refresh the screen
          const shown = await Promise.race([onChange(), new Promise((_, no) => setTimeout(() => no(new Error("Refresh timed out")), 15000))]);
          L.done = Date.now();
          // a view older than the latest change announced: fetch again (at most 3 times in a row)
          behind = typeof shown === "number" && typeof L.rev === "number" && shown < L.rev ? behind + 1 : 0;
        } while ((L.again || (behind && behind <= 3)) && !L.closed);
        L.last = Date.now();
      } catch (e) {
        if (e.status === 401 || e.status === 403) L.closed = true;
        else { L.rev = null; console.warn("Live update failed; will retry", e); } // never stay stuck on a failed refresh
      }
      finally { L.busy = false; }
      mark();
    };
    const connect = () => {
      if (L.closed) return;
      try {
        const ws = new WebSocket(`${location.protocol === "https:" ? "wss" : "ws"}://${location.host}/ws/arena/${sid}${query}`);
        L.ws = ws;
        ws.onopen = () => { L.alive = true; mark(); };
        ws.onmessage = (m) => { try { changed(JSON.parse(m.data).rev); } catch {} };
        ws.onclose = () => { L.alive = false; mark(); if (!L.closed) setTimeout(connect, 2500); };
        ws.onerror = () => { try { ws.close(); } catch {} };
      } catch { L.alive = false; mark(); }
    };
    connect();
    L.poll = setInterval(() => { if (!L.alive && !L.closed) changed(); }, 4000); // fallback when the socket is down
    window.addEventListener("hashchange", function off() { if (live === L) stopLive(); window.removeEventListener("hashchange", off); });
    mark();
    return L;
  }
  function timerLoop(fn) { clearInterval(tick); tick = setInterval(fn, 250); fn(); }
  function remainingOf(timer, offset, extra = 0) {
    if (!timer) return null;
    if (timer.state === "paused") return timer.remaining;
    if (timer.state === "open" && timer.deadline_at) return timer.deadline_at + extra - (Date.now() / 1000 + offset);
    return null;
  }

  /* ---------------------------------------------------------------- set-up landing */
  async function viewSetup(caseId) {
    const [c, sessions, m, presets] = await Promise.all([api(`/api/cases/${caseId}`), api(`/api/cases/${caseId}/arena`), getMeta(), api("/api/arena/presets")]);
    if (c.status !== "ready") { app.innerHTML = `<div class="card"><h2>This case isn't ready yet</h2><a class="btn" href="#/case/${c.id}">Back to the case</a></div>`; return; }
    app.innerHTML = `
      <a href="#/case/${c.id}" class="small">← ${esc(c.title)}</a>
      <div class="arena-hero card">
        <div><span class="arena-kicker">🏆 Case Arena</span><h1>Turn this case into a live class game</h1>
          <p class="muted">Casewright reads the case (its dilemma, facts, stakeholders and options) and proposes a game plan for up to 100 students, playing individually or in teams. A game is drafted automatically for every new case; you review and approve it before students join with a code or QR code.</p></div>
        <div class="field"><label for="arPreset">Format</label>
          <select id="arPreset"><option value="">Let Casewright recommend a format</option>
            ${Object.entries(m.presets).map(([k, p]) => `<option value="${k}">${esc(p.name)} (${esc(p.duration)})</option>`).join("")}
            ${presets.mine.length ? `<optgroup label="My presets">${presets.mine.map((p) => `<option value="mine:${p.id}">${esc(p.name)}</option>`).join("")}</optgroup>` : ""}
          </select></div>
        <div class="actions"><button class="btn big" id="arGo">✨ Design the game</button>
          ${m.demo ? `<span class="muted small">Demo mode: the game plan and scores come from rules, not AI.</span>` : ""}</div>
      </div>
      <div class="arena-presets">${Object.entries(m.presets).map(([k, p]) => `<div class="tile"><b>${esc(p.name)}</b><div class="muted small">${esc(p.duration)}</div><p class="small">${esc(p.description)}</p></div>`).join("")}</div>
      <h2 style="margin-top:28px">Games for this case</h2>
      ${sessions.length ? `<div class="card">${sessions.map((s) => `<div class="case-item"><div><a href="#/arena/${s.id}"><b>${esc(s.title)}</b></a>
          <div class="muted small">${when(s.created_at)}${s.auto ? " · drafted automatically with the case" : ""} · ${s.play_mode === "individual" ? `individual play, up to ${s.max_players} students` : `${s.teams} team(s)`} · ${s.players} joined${s.status === "lobby" || s.status === "live" ? ` · code ${esc(s.code)}` : ""}</div></div>
          ${statusPill(s.status)}${s.status === "setup" ? `<a class="btn small" href="#/arena/${s.id}">Review and open</a>` : ""}${s.players ? `<a class="btn ghost small" href="#/arena/${s.id}/rankings">Rankings</a>` : ""}
          <button class="btn ghost small" data-del="${s.id}" aria-label="Delete session">🗑</button></div>`).join("")}</div>` : `<p class="muted">No sessions yet.</p>`}`;
    $("#arGo").onclick = async (e) => {
      busy(e.target, true, "Designing…");
      const v = $("#arPreset").value;
      try {
        const s = await api(`/api/cases/${c.id}/arena`, { method: "POST", json: v.startsWith("mine:") ? { preset_id: v.slice(5) } : { preset: v || null } });
        location.hash = `#/arena/${s.id}`;
      } catch (err) { busy(e.target, false); toast(err.message, true); }
    };
    $$("[data-del]").forEach((b) => (b.onclick = async () => {
      if (!confirm("Delete this session and all its results?")) return;
      await api(`/api/arena/sessions/${b.dataset.del}`, { method: "DELETE" }); viewSetup(caseId);
    }));
  }

  /* ---------------------------------------------------------------- all games + rankings (instructor portal) */
  const STATUS_LABEL = { generating: "Drafting the game…", setup: "Ready for you to review", lobby: "Open: students joining", live: "Playing now", ended: "Finished", failed: "Couldn't draft" };
  const statusPill = (s) => `<span class="pill ${s === "ended" ? "ready" : s === "failed" ? "failed" : s === "setup" ? "warn" : "running"}">${esc(STATUS_LABEL[s] || s)}</span>`;

  async function viewGames() {
    const games = await api("/api/arena/sessions");
    app.innerHTML = `<div class="case-head"><div><h1>Case Arena games</h1><p class="muted" style="margin:0">Every case you write gets a game for your students. Review a drafted game, open it, then share the link or QR code. Rankings stay here after the game ends.</p></div></div>
      ${games.length ? `<div class="card"><table class="ar-table ar-games"><thead><tr><th>Game</th><th>Status</th><th class="num">Students</th><th>Leader</th><th></th></tr></thead><tbody>
        ${games.map((g) => `<tr><td><a href="#/arena/${g.id}"><b>${esc(g.case_title || g.title)}</b></a><div class="muted small">${when(g.created_at)} · ${g.play_mode === "individual" ? "individual play" : `${g.teams} team(s)`}${g.status === "lobby" || g.status === "live" ? ` · code <b>${esc(g.code)}</b>` : ""}</div></td>
          <td>${statusPill(g.status)}</td><td class="num">${g.players} / ${g.max_players}</td>
          <td>${g.leader ? `${esc(g.leader.name)} <span class="muted small">(${g.leader.total})</span>` : `<span class="muted small">—</span>`}</td>
          <td class="ar-tools">${g.status === "setup" ? `<a class="btn small" href="#/arena/${g.id}">Review and open</a>` : ""}${g.players ? `<a class="btn ghost small" href="#/arena/${g.id}/rankings">Rankings</a>` : ""}</td></tr>`).join("")}</tbody></table></div>`
        : `<div class="card"><p>No games yet. Write a case and a game is drafted for it automatically, or open a case and click <b>🏆 Case Arena</b>.</p><a class="btn" href="#/new">New case</a></div>`}`;
  }

  async function viewRankings(sid) {
    const r = await api(`/api/arena/sessions/${sid}/rankings`);
    const solo = r.play_mode === "individual";
    const played = r.rounds.slice(0, r.played);
    app.innerHTML = `<a href="#/arena/${sid}" class="small no-print">← Back to the game</a>
      <div class="case-head"><div><h1>Rankings: ${esc(r.case_title || r.title)}</h1>
        <p class="muted" style="margin:0">${statusPill(r.status)} · ${r.players} student(s)${solo ? "" : ` in ${r.rows.length} team(s)`} · ${r.played} of ${r.rounds.length} round(s) played${r.status !== "ended" ? " · includes rounds not yet revealed to the class" : ""}</p></div>
        <div class="toolbar no-print"><input type="search" id="rkFind" placeholder="Find a ${solo ? "student" : "team or student"}…" aria-label="Find"><a class="btn ghost small" href="/api/arena/sessions/${sid}/export.csv?kind=results">⬇ CSV</a><button class="btn ghost small" id="rkPrint">🖨 Print</button></div></div>
      <div class="card"><table class="ar-table ar-rank"><thead><tr><th class="num">#</th><th>${solo ? "Student" : "Team"}</th>${played.map((x, i) => `<th class="num" title="${esc(x.title)}">R${i + 1}</th>`).join("")}<th class="num">Quality</th><th class="num">Speed</th><th class="num">Bonus</th><th class="num">Total</th></tr></thead><tbody>
        ${r.rows.map((x) => `<tr data-find="${esc((x.name + " " + x.members.join(" ")).toLowerCase())}" class="${x.disqualified ? "dq" : ""} ${x.rank && x.rank <= 3 ? "top" : ""}"><td class="num">${x.rank ? (x.rank <= 3 ? ["🥇", "🥈", "🥉"][x.rank - 1] : x.rank) : "–"}</td>
          <td>${esc(x.emblem || "")} <b>${esc(x.name)}</b>${!solo && x.members.length ? `<div class="muted small">${x.members.map(esc).join(", ")}</div>` : ""}${x.disqualified ? ` <span class="pill failed">disqualified</span>` : ""}</td>
          ${played.map((_, i) => `<td class="num">${x.rounds[i] == null ? "–" : x.rounds[i]}</td>`).join("")}
          <td class="num">${x.quality}</td><td class="num">${x.speed}</td><td class="num">${x.bonus}</td><td class="num"><b>${x.total}</b></td></tr>`).join("") || `<tr><td colspan="${6 + played.length}" class="muted">Nobody has joined yet.</td></tr>`}</tbody></table>
        <p class="muted small">Quality is out of 100 per round; speed points go only to complete answers above the quality threshold. ${esc(r.disclaimer)}</p></div>`;
    $("#rkFind").oninput = (e) => { const q = e.target.value.trim().toLowerCase(); $$("[data-find]").forEach((tr) => (tr.hidden = !!q && !tr.dataset.find.includes(q))); };
    $("#rkPrint").onclick = () => window.print();
  }

  /* ---------------------------------------------------------------- host: game plan editor + console */
  const H = { s: null, bp: null, dirty: false, sel: null };

  async function viewHost(sid) {
    await getMeta();
    H.s = await api(`/api/arena/sessions/${sid}`);
    H.bp = H.s.blueprint; H.dirty = false;
    drawHost();
    startLive(sid, "", async () => {
      const s = await api(`/api/arena/sessions/${sid}`);
      if (s.status === "setup" && H.s.status === "setup") {
        // The editor holds the plan being edited: keep it (and its revision, so a conflicting save is caught)
        // unless the plan changed elsewhere and there is nothing unsaved here.
        if (H.dirty || s.rev === H.s.rev) return;
        H.s = s; H.bp = s.blueprint; drawPlan(); return;
      }
      H.s = s; H.bp = s.blueprint;
      drawHost();
    }, "#arConn");
  }

  function drawHost() {
    const s = H.s;
    if (s.status === "generating") {
      app.innerHTML = `<div class="card arena-wait"><span class="spinner dark"></span><h2>Designing your Case Arena…</h2><p class="muted">Reading the case, its evidence and stakeholders to propose rounds, twists, puzzles and a simulation model. This usually takes under a minute.</p><span id="arConn" class="conn"></span></div>`;
      return;
    }
    if (s.status === "failed") {
      app.innerHTML = `<div class="card"><h2>That didn't work</h2><p>${esc(s.error || "Couldn't design the game.")}</p><button class="btn" id="arRetry">Try again</button> <a class="btn ghost" href="#/case/${s.case_id}/arena">Back</a></div>`;
      $("#arRetry").onclick = async () => { await api(`/api/arena/sessions/${s.id}/regenerate`, { method: "POST", json: {} }); viewHost(s.id); };
      return;
    }
    if (s.status === "setup") return drawPlan();
    drawConsole();
  }

  /* ---- game plan editor */
  function drawPlan() {
    const s = H.s, bp = H.bp, m = meta;
    const twOpt = (sel) => bp.twists.map((t) => `<option value="${t.id}" ${t.id === sel ? "selected" : ""}>${esc(t.title)}${t.approved ? "" : " (not approved)"}</option>`).join("");
    const wcOpt = (sel) => bp.wildcards.map((w) => `<option value="${w.id}" ${w.id === sel ? "selected" : ""}>${esc(w.text)}</option>`).join("");
    const roundCard = (r, i) => `
      <div class="ar-round" data-i="${i}">
        <div class="ar-round-head"><span class="ar-letter">${m.modes[r.mode].letter}</span><b>${esc(m.modes[r.mode].name)}</b>
          <span class="muted small">${esc(m.modes[r.mode].purpose)}</span>
          <span class="psec-tools"><button data-up="${i}" aria-label="Move up">↑</button><button data-down="${i}" aria-label="Move down">↓</button><button data-rm="${i}" aria-label="Remove round">✕</button></span></div>
        <div class="row"><div class="field" style="flex:3"><label>Title</label><input type="text" data-f="title" value="${esc(r.title)}"></div>
          <div class="field" style="flex:1"><label>Minutes</label><input type="number" min="1" max="60" data-f="minutes" value="${r.minutes}"></div></div>
        <div class="field"><label>Instructions teams will see</label><textarea data-f="instructions" style="min-height:70px">${esc(r.instructions)}</textarea></div>
        <div class="row small">
          <label class="ar-check"><input type="checkbox" data-f="speed_bonus" ${r.speed_bonus ? "checked" : ""}> Speed bonus (valid answers only)</label>
          <label class="ar-check">Revisions <select data-f="revisions"><option value="" ${r.revisions === null || r.revisions === undefined ? "selected" : ""}>Session default</option><option value="1" ${r.revisions === true ? "selected" : ""}>Allowed</option><option value="0" ${r.revisions === false ? "selected" : ""}>One answer only</option></select></label>
          <label class="ar-check">Rubric <select data-f="rubric">${Object.keys(m.rubrics).map((k) => `<option ${r.rubric === k ? "selected" : ""}>${k}</option>`).join("")}</select></label>
          ${r.mode === "plot_twist" ? `<label class="ar-check">Twist <select data-f="twist_id">${twOpt(r.twist_id)}</select></label>` : ""}
          ${r.mode === "wildcard" ? `<label class="ar-check">Wildcard <select data-f="wildcard_id">${wcOpt(r.wildcard_id)}</select></label>` : ""}
          ${r.mode === "challenge" ? `<label class="ar-check">Reply minutes <input type="number" min="1" max="20" data-f="reply_minutes" value="${r.reply_minutes || 4}" style="width:70px"></label>` : ""}
        </div>
        <div class="muted small">Evidence teams may use: ${(r.evidence || []).map((e) => `<span class="chip">${esc(e)}</span>`).join(" ") || "all of the case"}${r.clue ? ` · Clue: ${esc(r.clue)}` : ""}</div>
      </div>`;
    const rubric = (k) => { const crit = bp.rubrics[k]; const sum = crit.reduce((a, c) => a + Number(c.points || 0), 0);
      return `<div class="ar-rubric"><h4>${esc(k)} <span class="pill ${sum === 100 ? "ready" : "failed"}" data-sum="${k}">${sum}/100</span></h4>${crit.map((c, j) => `<div class="ar-crit"><span>${esc(c.label)}</span><input type="number" min="0" max="100" data-rk="${k}" data-rj="${j}" value="${c.points}"></div>`).join("")}</div>`; };
    const usedKinds = [...new Set(bp.rounds.map((r) => r.rubric))];
    const st = bp.settings, ex = bp.extract || {};
    const needsMarket = bp.rounds.some((r) => r.mode === "market_shock"), needsEscape = bp.rounds.some((r) => r.mode === "escape"),
      needsRoles = bp.rounds.some((r) => r.mode === "negotiation"), needsTwist = bp.rounds.some((r) => r.mode === "plot_twist");
    app.innerHTML = `
      <a href="#/case/${s.case_id}/arena" class="small">← ${esc(s.case_title)}</a>
      <div class="case-head"><div><span class="arena-kicker">🏆 Case Arena · game plan</span><h1>${esc(s.title)}</h1>
        <p class="muted">Nothing is shown to students until you open the lobby. Edit any wording, timing or scoring; approve the twist and simulation assumptions.</p></div>
        <div class="toolbar"><span id="arSaved" class="muted small"></span><button class="btn ghost" id="arSave">Save</button><button class="btn ghost" id="arPreset">Save as my preset</button><button class="btn" id="arOpen">Approve and open lobby →</button></div></div>
      <div class="ar-note" id="arProblems"></div>
      <div class="card ar-rec"><b>Recommended format: ${esc(m.presets[bp.recommended_preset]?.name || bp.recommended_preset)}</b> <span class="muted">${esc(bp.recommendation_reason || "")}</span>
        <div class="chips" style="margin-top:8px">${Object.entries(m.presets).map(([k, p]) => `<button class="chip ${bp.preset === k ? "on" : ""}" data-preset="${k}">${esc(p.name)}</button>`).join("")}</div></div>
      <div class="ar-plan">
        <div>
          <h2>Rounds</h2>
          ${bp.rounds.map(roundCard).join("")}
          <div class="actions"><select id="arAddMode">${Object.entries(m.modes).map(([k, v]) => `<option value="${k}">${v.letter}. ${esc(v.name)}</option>`).join("")}</select><button class="btn ghost small" id="arAdd">+ Add round</button></div>
          ${needsTwist ? `<h2>Plot twists <span class="muted small">(hypothetical; approve before play)</span></h2>${bp.twists.map((t, i) => `<div class="ar-item"><div class="row"><input type="text" data-tw="${i}" data-k="title" value="${esc(t.title)}"><label class="ar-check"><input type="checkbox" data-tw="${i}" data-k="approved" ${t.approved ? "checked" : ""}> Approved</label></div><textarea data-tw="${i}" data-k="description" style="min-height:60px">${esc(t.description)}</textarea></div>`).join("")}` : ""}
          ${needsMarket ? `<h2>Market Shock model <span class="muted small">(index points per 10% of budget; shown to students)</span></h2>
            <div class="ar-item"><table class="ar-table"><tr><th>Lever</th>${Object.values(m.metrics).map((x) => `<th>${esc(x)}</th>`).join("")}</tr>
            ${bp.market.levers.map((lv, i) => `<tr><td><input type="text" data-lv="${i}" data-k="name" value="${esc(lv.name)}"></td>${Object.keys(m.metrics).map((k) => `<td><input type="number" min="-10" max="10" data-lv="${i}" data-e="${k}" value="${lv.effects[k]}"></td>`).join("")}</tr>`).join("")}
            <tr><td><b>Shock:</b> <input type="text" data-shock="title" value="${esc(bp.market.shock.title)}"></td>${Object.keys(m.metrics).map((k) => `<td><input type="number" min="-25" max="25" data-se="${k}" value="${bp.market.shock.effects[k]}"></td>`).join("")}</tr></table>
            <textarea data-shock="description" style="min-height:50px">${esc(bp.market.shock.description)}</textarea>
            <label>Stated assumptions (one per line)</label><textarea id="arAssump" style="min-height:70px">${esc((bp.market.assumptions || []).join("\n"))}</textarea>
            <label class="ar-check"><input type="checkbox" id="arMktOk" ${bp.market.approved ? "checked" : ""}> I approve this simulation model and its assumptions</label></div>` : ""}
          ${needsEscape ? `<h2>Evidence Escape puzzles</h2>${bp.puzzles.map((p, i) => `<div class="ar-item"><div class="muted small">${esc(p.kind.replace(/_/g, " "))}${p.inference ? " · inference" : ""} · ${(p.evidence || []).join(", ")}</div><input type="text" data-pz="${i}" data-k="prompt" value="${esc(p.prompt)}">
              <div class="small">${p.options.map((o, j) => `<label class="ar-check"><input type="radio" name="pz${i}" data-pz="${i}" data-ans="${j}" ${j === p.answer_index ? "checked" : ""}> ${esc(o)}</label>`).join("")}</div><div class="muted small">Explanation: ${esc(p.explanation)}</div></div>`).join("")}` : ""}
          ${needsRoles ? `<h2>Negotiation roles</h2>${bp.roles.map((r) => `<div class="ar-item"><b>${esc(r.stakeholder)}</b><div class="small">Objectives: ${esc(r.objectives)}</div><div class="small muted">Constraints: ${esc(r.constraints)}</div></div>`).join("")}` : ""}
        </div>
        <aside>
          <div class="card"><h3>Scoring rubrics</h3><p class="muted small">Quality is out of 100 per round. A speed bonus of at most ${st.speed_max} points is added separately, only for complete answers scoring at least ${st.quality_threshold}.</p>${usedKinds.map(rubric).join("")}</div>
          <div class="card"><h3>Players and settings</h3>
            <div class="field"><label for="arMode">How students play</label><select id="arMode">${Object.entries(m.play_modes).map(([k, l]) => `<option value="${k}" ${st.play_mode === k ? "selected" : ""}>${esc(l)}</option>`).join("")}</select></div>
            <div class="row"><div class="field"><label for="arMax">Class size (max students)</label><input type="number" id="arMax" min="2" max="${m.max_players}" value="${st.max_players}"></div>
            ${st.play_mode === "individual" ? `<div class="field"><label>Places</label><div class="muted small" style="padding-top:8px">One per student (${st.max_players})</div></div>` : `<div class="field"><label for="arTeams">Teams</label><input type="number" id="arTeams" min="2" max="${Math.min(m.max_teams, st.max_players)}" value="${st.teams}"></div>`}</div>
            <div class="row">
            <div class="field"><label>Quality threshold</label><input type="number" id="arThr" min="0" max="100" value="${st.quality_threshold}"></div>
            <div class="field"><label>Max speed bonus</label><input type="number" id="arSpd" min="0" max="5" value="${st.speed_max}"></div></div>
            ${st.play_mode === "individual" ? "" : `<div class="field"><label>Team names <span class="hint">(one per line; teams pick from these)</span></label><textarea id="arNames" style="min-height:90px">${esc(st.team_names.join("\n"))}</textarea></div>`}
            ${[["allow_custom_names", "Teams may choose their own name"], ["multi_device", "Several devices per team (join with team PIN)"], ["revisions", "Allow revisions before the deadline"], ["leaderboard_to_teams", "Show the leaderboard on team screens"], ["share_submissions", "Teams see other teams' answers after reveal"], ["anonymous_review", "Anonymous Challenge Arena reviews"], ["show_excerpts", "Projector may show excerpts you approve"], ["powerups", "Power-ups"], ["audience_vote", "Audience vote"], ["missions", "Secret missions"], ["streaks", "Momentum bonus for consecutive strong rounds"], ["roles_rotation", "Rotate team roles each round"], ["calm", "Calm, low-distraction projector"]].filter(([k]) => st.play_mode !== "individual" || !["allow_custom_names", "multi_device", "roles_rotation"].includes(k)).map(([k, l]) => `<label class="ar-check"><input type="checkbox" data-set="${k}" ${st[k] ? "checked" : ""}> ${l}</label>`).join("")}
          </div>
          <details class="card"><summary><b>What Casewright found in the case</b> <span class="muted small">(instructor only)</span></summary>
            <p class="small"><b>Dilemma:</b> ${esc(ex.dilemma || "")}</p><p class="small"><b>Decision authority:</b> ${esc(ex.decision_authority || "")} · <b>Deadline:</b> ${esc(ex.deadline || "")}</p>
            <p class="small"><b>Options:</b></p><ul class="small">${(ex.options || []).map((o) => `<li>${esc(o.name)}${o.origin === "student_possibility" ? " <i>(possible student idea)</i>" : ""}</li>`).join("")}</ul>
            <p class="small"><b>Constraints:</b> ${esc((ex.constraints || []).join("; "))}</p><p class="small"><b>Ethical tensions:</b> ${esc((ex.ethical_tensions || []).join("; "))}</p></details>
        </aside>
      </div>`;
    showProblems(s.problems);
    const touch = () => { H.dirty = true; $("#arSaved").textContent = "Unsaved changes"; };
    $$(".ar-round").forEach((el) => {
      const r = bp.rounds[+el.dataset.i];
      $$("[data-f]", el).forEach((inp) => (inp.oninput = inp.onchange = () => {
        const f = inp.dataset.f;
        if (f === "speed_bonus") r[f] = inp.checked;
        else if (f === "minutes" || f === "reply_minutes") r[f] = Number(inp.value);
        else if (f === "revisions") r[f] = inp.value === "" ? null : inp.value === "1";
        else r[f] = inp.value;
        touch();
      }));
    });
    const move = (i, d) => { const j = i + d; if (j < 0 || j >= bp.rounds.length) return; [bp.rounds[i], bp.rounds[j]] = [bp.rounds[j], bp.rounds[i]]; touch(); drawPlan(); H.dirty = true; };
    $$("[data-up]").forEach((b) => (b.onclick = () => move(+b.dataset.up, -1)));
    $$("[data-down]").forEach((b) => (b.onclick = () => move(+b.dataset.down, 1)));
    $$("[data-rm]").forEach((b) => (b.onclick = () => { if (bp.rounds.length < 2) return toast("Keep at least one round.", true); bp.rounds.splice(+b.dataset.rm, 1); drawPlan(); H.dirty = true; }));
    $("#arAdd").onclick = () => {
      const mode = $("#arAddMode").value, mm = m.modes[mode], t = (bp.content && bp.content.round_texts || {})[mode] || {};
      bp.rounds.push({ id: uid().slice(0, 8), mode, title: t.title || mm.name, purpose: t.purpose || mm.purpose, instructions: t.instructions || mm.purpose,
        evidence: t.evidence || [], clue: t.clue || "", prep: t.prep || "", minutes: mm.minutes, speed_bonus: mm.speed, revisions: null, rubric: mm.rubric,
        twist_id: mode === "plot_twist" ? (bp.twists[0] || {}).id : undefined, wildcard_id: mode === "wildcard" ? (bp.wildcards[0] || {}).id : undefined, reply_minutes: mode === "challenge" ? 4 : undefined });
      drawPlan(); H.dirty = true;
    };
    $$("[data-tw]").forEach((inp) => (inp.oninput = inp.onchange = () => { const t = bp.twists[+inp.dataset.tw]; t[inp.dataset.k] = inp.type === "checkbox" ? inp.checked : inp.value; touch(); }));
    $$("[data-lv]").forEach((inp) => (inp.oninput = () => { const lv = bp.market.levers[+inp.dataset.lv]; if (inp.dataset.e) lv.effects[inp.dataset.e] = Number(inp.value); else lv[inp.dataset.k] = inp.value; bp.market.approved = false; const ok = $("#arMktOk"); if (ok) ok.checked = false; touch(); }));
    $$("[data-se]").forEach((inp) => (inp.oninput = () => { bp.market.shock.effects[inp.dataset.se] = Number(inp.value); touch(); }));
    $$("[data-shock]").forEach((inp) => (inp.oninput = () => { bp.market.shock[inp.dataset.shock] = inp.value; touch(); }));
    if ($("#arAssump")) $("#arAssump").oninput = (e) => { bp.market.assumptions = e.target.value.split("\n").map((x) => x.trim()).filter(Boolean); touch(); };
    if ($("#arMktOk")) $("#arMktOk").onchange = (e) => { bp.market.approved = e.target.checked; touch(); };
    $$("[data-pz]").forEach((inp) => (inp.oninput = inp.onchange = () => { const p = bp.puzzles[+inp.dataset.pz]; if (inp.dataset.ans !== undefined) p.answer_index = +inp.dataset.ans; else p[inp.dataset.k] = inp.value; touch(); }));
    $$("[data-rk]").forEach((inp) => (inp.oninput = () => {
      const k = inp.dataset.rk; bp.rubrics[k][+inp.dataset.rj].points = Number(inp.value);
      const sum = bp.rubrics[k].reduce((a, c) => a + Number(c.points || 0), 0), pill = $(`[data-sum="${k}"]`);
      pill.textContent = `${sum}/100`; pill.className = "pill " + (sum === 100 ? "ready" : "failed"); touch();
    }));
    $$("[data-set]").forEach((inp) => (inp.onchange = () => { st[inp.dataset.set] = inp.checked; touch(); }));
    if ($("#arTeams")) $("#arTeams").oninput = (e) => { st.teams = Number(e.target.value); touch(); };
    $("#arMax").oninput = (e) => { st.max_players = Math.max(2, Math.min(m.max_players, Number(e.target.value) || 2)); if (st.play_mode === "individual") st.teams = st.max_players; touch(); };
    $("#arMode").onchange = (e) => {
      st.play_mode = e.target.value;
      if (st.play_mode === "individual") { st.teams = st.max_players; st.roles_rotation = false; st.multi_device = true; st.allow_custom_names = true; }
      else st.teams = Math.min(st.teams, 20);
      drawPlan(); H.dirty = true;
    };
    $("#arThr").oninput = (e) => { st.quality_threshold = Number(e.target.value); touch(); };
    $("#arSpd").oninput = (e) => { st.speed_max = Number(e.target.value); touch(); };
    if ($("#arNames")) $("#arNames").oninput = (e) => { st.team_names = e.target.value.split("\n").map((x) => x.trim()).filter(Boolean); touch(); };
    $$("[data-preset]").forEach((b) => (b.onclick = async () => {
      if (H.dirty && !confirm("Replace the rounds with this format? Unsaved edits to rounds will be lost.")) return;
      H.s = await api(`/api/arena/sessions/${s.id}/apply-preset`, { method: "POST", json: { preset: b.dataset.preset } });
      H.bp = H.s.blueprint; H.dirty = false; drawPlan();
    }));
    $("#arSave").onclick = (e) => savePlan(e.target);
    $("#arPreset").onclick = async () => {
      const name = prompt("Name this preset (rounds, timings, rubrics and settings are saved, not the case content):");
      if (!name) return;
      if (H.dirty && !(await savePlan())) return;
      await api("/api/arena/presets", { method: "POST", json: { name, session_id: s.id } }); toast("Preset saved. Choose it when you launch Case Arena from any case.");
    };
    $("#arOpen").onclick = async (e) => {
      if (H.dirty && !(await savePlan())) return;
      busy(e.target, true, "Opening…");
      try { H.s = await api(`/api/arena/sessions/${s.id}/open`, { method: "POST" }); H.bp = H.s.blueprint; drawHost(); }
      catch (err) { busy(e.target, false); showProblems([err.message]); toast(err.message, true); }
    };
  }
  function showProblems(list) {
    const el = $("#arProblems"); if (!el) return;
    el.hidden = !list || !list.length;
    el.innerHTML = list && list.length ? `<b>Before teams can join:</b><ul>${list.map((p) => `<li>${esc(p)}</li>`).join("")}</ul>` : "";
  }
  async function savePlan(btn) {
    busy(btn, true, "Saving…");
    try {
      const r = await api(`/api/arena/sessions/${H.s.id}/blueprint`, { method: "PUT", json: { blueprint: H.bp, rev: H.s.rev } });
      H.s.rev = r.rev; H.bp = r.blueprint; H.s.blueprint = r.blueprint; H.s.problems = r.problems; H.dirty = false;
      busy(btn, false); $("#arSaved").textContent = "✓ Saved"; showProblems(r.problems); return true;
    } catch (e) { busy(btn, false); toast(e.message, true); if (/another window/.test(e.message)) { viewHost(H.s.id); } return false; }
  }

  /* ---- host console */
  async function act(action, extra = {}) {
    try { H.s = await api(`/api/arena/sessions/${H.s.id}/action`, { method: "POST", json: { action, ...extra } }); H.bp = H.s.blueprint; drawConsole(); }
    catch (e) { toast(e.message, true); }
  }
  function screenUrl() { return `${location.origin}${location.pathname}#/arena/${H.s.id}/screen?k=${H.s.screen_key}`; }

  function drawConsole() {
    const s = H.s, bp = s.blueprint, st = s.state || {}, rnd = bp.rounds[s.round_idx], m = meta;
    const next = bp.rounds[s.round_idx + 1];
    const open = s.round_state === "open", paused = s.round_state === "paused", locked = s.round_state === "locked", revealed = s.round_state === "revealed";
    const btn = (a, label, cls = "ghost", extra = "") => `<button class="btn ${cls} small" data-act="${a}" ${extra}>${label}</button>`;
    let controls = "";
    if (s.status === "lobby") controls = btn("start", "▶ Start the game", "");
    else if (s.status === "live") {
      if (!rnd || locked || revealed) controls += next ? btn("release", `▶ Release round ${s.round_idx + 2}: ${esc(next.title)}`, revealed || !rnd ? "" : "ghost") : "";
      if (open) controls += btn("pause", "⏸ Pause") + btn("extend", "+1 min") + btn("lock", "🔒 Lock submissions", "");
      if (paused) controls += btn("resume", "▶ Resume", "") + btn("extend", "+1 min") + btn("lock", "🔒 Lock");
      if (rnd && rnd.mode === "challenge" && locked && st.phase !== "reply") controls += btn("open_reply", "↩ Open right of reply", "");
      if (rnd && rnd.mode === "boardroom" && (locked || revealed)) controls += st.vote2_open ? btn("close_vote2", "Close second vote") : btn("open_vote2", "🗳 Open second vote");
      if (locked) controls += btn("reveal", "✨ Reveal results", "");
      controls += btn(s.leaderboard_hidden ? "show_board" : "hide_board", s.leaderboard_hidden ? "Show leaderboard" : "Hide leaderboard");
      if (bp.settings.audience_vote) controls += st.audience && st.audience.open ? btn("audience_close", "Close audience vote") : `<button class="btn ghost small" id="arAud">👏 Audience vote</button>`;
      controls += btn("end", "🏁 End game", "ghost ar-end");
    }
    const tl = s.teams_detail || [];
    app.innerHTML = `
      <div class="ar-console">
        <div class="ar-top card">
          <div><a href="#/case/${s.case_id}" class="small">← ${esc(s.case_title)}</a><h1 style="margin:4px 0">${esc(s.title)}</h1>
            <div class="muted small">${s.status === "ended" ? "Game over" : s.status === "lobby" ? "Lobby open: teams are joining" : rnd ? `Round ${s.round_idx + 1} of ${bp.rounds.length}: ${esc(rnd.title)} · ${esc(s.round_state)}${st.phase && st.phase !== "main" ? " · " + esc(st.phase) : ""}` : "Ready to release round 1"} <span id="arConn" class="conn"></span></div></div>
          <div class="ar-code"><div class="muted small">Join at</div><div class="ar-codebig">${esc(s.code)}</div><div class="small"><a href="${esc(localUrl(s.join_url))}" target="_blank" rel="noopener">${esc(localUrl(s.join_url))}</a></div></div>
          <img class="ar-qr" src="/api/arena/sessions/${s.id}/qr.svg" alt="QR code to join this session">
          <div class="ar-timer" id="arTimer"></div>
        </div>
        <div class="toolbar ar-controls">${controls}
          <a class="btn ghost small" href="${esc(screenUrl())}" target="_blank" rel="noopener">📺 Open projector view</a>
          <label class="ar-check small"><input type="checkbox" id="arCalm" ${bp.settings.calm ? "checked" : ""}> Calm projector</label>
          <a class="btn ghost small" href="#/arena/${s.id}/rankings">🏅 Rankings</a><a class="btn ghost small" href="/api/arena/sessions/${s.id}/export.csv">⬇ Results CSV</a><a class="btn ghost small" href="/api/arena/sessions/${s.id}/export.csv?kind=audit">⬇ Audit CSV</a></div>
        ${s.demo ? `<div class="ar-note">Demo mode: scores come from a simple rule-based heuristic, not AI. Review and override them as needed.</div>` : ""}
        <div class="ar-grid">
          <div>
            ${rnd ? `<div class="card"><h3>${m.modes[rnd.mode].letter}. ${esc(rnd.title)}</h3><p class="small">${esc(rnd.instructions)}</p>${rnd.prep ? `<p class="muted small">Prep: ${esc(rnd.prep)}</p>` : ""}${roundExtras(s, rnd)}</div>` : ""}
            <div class="card"><h3>${bp.settings.play_mode === "individual" ? `Players (${tl.length}/${bp.settings.max_players})` : `Teams (${tl.length}/${bp.settings.teams})`}</h3>
              <table class="ar-table ar-teams"><thead><tr><th>Team</th><th>PIN</th><th>Status</th><th>Score this round</th><th></th></tr></thead><tbody>
              ${tl.map((t) => `<tr class="${t.disqualified ? "dq" : ""}"><td><span class="ar-em" style="background:${esc(t.color)}">${esc(t.emblem)}</span> <b>${esc(t.name)}</b><div class="muted small">${t.members.length} member(s)${t.members.length ? ": " + t.members.map((x) => esc(x.display_name || "?")).join(", ") : ""}</div></td>
                <td><code>${t.pin}</code></td><td><span class="st st-${t.status}">${STATUS[t.status] || t.status}</span>${t.submissions.length ? `<div class="muted small">${t.submissions.map((x) => `${x.kind === "reply" ? "reply" : "v" + x.revision} ${fmtTime(x.server_ts)}${x.complete ? "" : " (incomplete)"}`).join("<br>")}</div>` : ""}</td>
                <td>${t.effective ? (t.effective.status === "ready" ? `<b>${t.effective.quality}</b>/100 <span class="muted small">${t.effective.source}${t.effective.approved ? " ✓" : ""}</span>` : `<span class="muted small">${t.effective.status === "pending" ? "<span class='spinner dark'></span> evaluating" : "failed"}</span>`) : ""}</td>
                <td class="ar-tools">${t.submissions.length ? `<button class="btn ghost small" data-review="${t.id}">Review</button>` : ""}<button class="btn ghost small" data-more="${t.id}" aria-label="More actions for ${esc(t.name)}">⋯</button></td></tr>`).join("") || `<tr><td colspan="5" class="muted">No teams yet. Show the projector view so students can scan the QR code.</td></tr>`}
              </tbody></table></div>
            ${(s.rebuttals || []).filter((r) => !r.decided).length ? `<div class="card"><h3>Rebuttal tokens</h3>${s.rebuttals.filter((r) => !r.decided).map((r) => `<div class="ar-item"><b>${esc(r.team_name)}</b> challenges <b>${esc(r.target_name)}</b>: “${esc(r.claim)}” <div class="muted small">Evidence: ${esc(r.evidence)}</div><div class="actions"><button class="btn small" data-reb="${r.id}" data-ok="1">Uphold (+2)</button><button class="btn ghost small" data-reb="${r.id}" data-ok="0">Not upheld</button></div></div>`).join("")}</div>` : ""}
            ${s.status === "ended" ? endPanel(s) : ""}
          </div>
          <aside>
            <div class="card"><h3>Leaderboard <span class="muted small">(live, incl. unrevealed rounds)</span></h3>${boardTable(s.leaderboard)}</div>
            <div class="card"><h3>Event log</h3><div class="ar-log">${(s.events || []).map((e) => `<div><span class="muted">${fmtTime(e.ts)}</span> ${esc(e.type.replace(/_/g, " "))}${e.payload && e.payload.team_id ? " · " + esc((tl.find((t) => t.id === e.payload.team_id) || {}).name || "") : ""}${e.payload && e.payload.title ? " · " + esc(e.payload.title) : ""}</div>`).join("")}</div></div>
          </aside>
        </div>
      </div>`;
    $$("[data-act]").forEach((b) => (b.onclick = () => {
      const a = b.dataset.act;
      if (a === "end" && !confirm("End the game for everyone and show the final results?")) return;
      act(a, a === "extend" ? { seconds: 60 } : {});
    }));
    const aud = $("#arAud");
    if (aud) aud.onclick = () => {
      const cat = prompt("Audience vote category:", "Most persuasive pitch");
      if (cat) act("audience_open", { category: cat });
    };
    $("#arCalm").onchange = (e) => act("settings", { settings: { calm: e.target.checked } });
    $$("[data-review]").forEach((b) => (b.onclick = () => reviewDialog(b.dataset.review)));
    $$("[data-more]").forEach((b) => (b.onclick = () => teamDialog(b.dataset.more)));
    $$("[data-reb]").forEach((b) => (b.onclick = async () => { await api(`/api/arena/sessions/${s.id}/rebuttals/${b.dataset.reb}`, { method: "POST", json: { accept: b.dataset.ok === "1" } }); refreshHost(); }));
    const pr = $("#arPrintRes"); if (pr) pr.onclick = () => window.print();
    const rd = $("#arDebrief"); if (rd) rd.onclick = async () => { await api(`/api/arena/sessions/${s.id}/debrief`, { method: "POST" }); refreshHost(); };
    const offset = s.timer.server_now - Date.now() / 1000;
    timerLoop(() => {
      const el = $("#arTimer"); if (!el) return;
      const r = remainingOf(s.timer, offset);
      el.innerHTML = r === null ? `<span class="muted">${s.round_state === "idle" ? "" : esc(s.round_state)}</span>` : `<span class="${r <= 0 ? "late" : r < 30 ? "soon" : ""}">${r <= 0 ? "Time's up" : mmss(r)}</span>${paused ? " <span class='muted small'>paused</span>" : ""}`;
    });
  }
  async function refreshHost() { H.s = await api(`/api/arena/sessions/${H.s.id}`); H.bp = H.s.blueprint; drawConsole(); }

  function roundExtras(s, rnd) {
    let h = "";
    if (s.distribution) {
      const bar = (o) => { const tot = Object.values(o).reduce((a, b) => a + b, 0) || 1; return Object.entries(o).map(([k, v]) => `<div class="ar-bar"><span>${esc(k)}</span><i style="width:${(v / tot) * 100}%"></i><b>${v}</b></div>`).join(""); };
      h += `<h4>Decision vote</h4>${bar(s.distribution.first)}${Object.keys(s.distribution.second).length ? `<h4>Second vote</h4>${bar(s.distribution.second)}` : ""}`;
    }
    if (s.simulation && Object.keys(s.simulation).length) {
      h += `<h4>Simulated consequences (instructor view)</h4><table class="ar-table small"><tr><th>Team</th>${Object.values(meta.metrics).map((x) => `<th>${esc(x)}</th>`).join("")}</tr>${Object.entries(s.simulation).map(([tid, r]) => `<tr><td>${esc((s.teams_detail.find((t) => t.id === tid) || {}).name || "")}</td>${Object.keys(meta.metrics).map((k) => `<td>${r.metrics[k]}</td>`).join("")}</tr>`).join("")}</table>`;
    }
    if (s.audience_results && s.audience_results.category) h += `<h4>Audience vote: ${esc(s.audience_results.category)} ${s.audience_results.open ? "(open)" : "(closed)"}</h4>${(s.audience_results.votes || []).map((v) => `<div>${esc(v.team)}: <b>${v.votes}</b></div>`).join("") || "<p class='muted small'>No votes yet.</p>"}`;
    return h;
  }

  function endPanel(s) {
    const d = (s.state || {}).debrief || {};
    const list = (t, arr) => (arr && arr.length ? `<h4>${t}</h4><ul>${arr.map((x) => `<li>${esc(x)}</li>`).join("")}</ul>` : "");
    return `<div class="card"><h3>Awards</h3>${(s.awards || []).map((a) => `<div class="ar-award"><b>${a.kind === "achievement" ? "🎖" : "🏆"} ${esc(a.title)}</b>: ${esc(a.team)} <div class="muted small">${esc(a.why)}</div></div>`).join("")}</div>
      <div class="card"><h3>Instructor debrief</h3>${d.status === "running" ? `<p><span class="spinner dark"></span> Writing the debrief…</p>` : d.status === "failed" ? `<p>${esc(d.error || "Failed.")}</p>` : `
        <p>${esc(d.summary || "")}</p>${list("Common misconceptions", d.misconceptions)}${list("Strong arguments", d.strong_arguments)}${list("Unsupported assumptions", d.unsupported_assumptions)}${list("Stakeholders overlooked", d.overlooked_stakeholders)}${list("Concepts worth revisiting", d.concepts_to_revisit)}
        ${(d.decision_changes || []).length ? `<h4>Decision changes between votes</h4><ul>${d.decision_changes.map((c) => `<li>${esc(c.team)}: ${esc(c.first || "–")} → ${esc(c.second)}${c.changed ? " <b>(changed)</b>" : ""}</li>`).join("")}</ul>` : ""}
        <h4>Student reflection prompt</h4><p class="quote">${esc(d.reflection_prompt || "")}</p><p class="muted small">${esc(d.disclaimer || "")}</p>`}
        <div class="actions"><button class="btn ghost small" id="arDebrief">↻ Regenerate debrief</button><button class="btn ghost small" id="arPrintRes">🖨 Print results</button></div></div>`;
  }

  // Show a submitted answer with readable labels; skip empty fields.
  function fieldList(obj) {
    const label = (k) => k.replace(/_/g, " ").replace(/^./, (c) => c.toUpperCase());
    const show = (v) => (v && typeof v === "object" ? Object.entries(v).map(([a, b]) => `${label(a)} ${b}`).join(", ") : String(v));
    const rows = Object.entries(obj || {}).filter(([, v]) => v !== "" && v != null && !(typeof v === "object" && !Object.keys(v).length));
    return rows.length ? rows.map(([k, v]) => `<div class="small"><b>${esc(label(k))}</b>: ${esc(show(v))}</div>`).join("") : `<p class="muted small">Nothing recorded.</p>`;
  }

  function boardTable(b) {
    if (!b || !b.rows || !b.rows.length) return `<p class="muted small">No scores yet.</p>`;
    return `<table class="ar-table ar-board"><thead><tr><th>#</th><th>Team</th><th class="num">Total</th></tr></thead><tbody>
      ${b.rows.map((r) => `<tr class="${r.disqualified ? "dq" : ""}"><td>${r.rank}${r.movement > 0 ? ` <span class="up">▲${r.movement}</span>` : r.movement < 0 ? ` <span class="down">▼${-r.movement}</span>` : ""}</td>
        <td>${esc(r.emblem || "")} ${esc(r.name)}<div class="muted small">Quality ${r.quality} · Speed ${r.speed} · Bonus ${r.bonus}</div></td><td class="num"><b>${r.total}</b></td></tr>`).join("")}</tbody></table>`;
  }

  function reviewDialog(teamId) {
    const s = H.s, t = s.teams_detail.find((x) => x.id === teamId), rnd = s.blueprint.rounds[s.round_idx];
    const form = Object.fromEntries([...(meta.forms[meta.modes[rnd.mode].form] || []), ...meta.forms.reply].map((f) => [f.key, f.label]));
    const sub = t.submissions[t.submissions.length - 1];
    const scores = sub.scores || [];
    const eff = scores.filter((x) => x.status === "ready").slice(-1)[0];
    const ai = scores.filter((x) => x.source !== "instructor" && x.status === "ready").slice(-1)[0];
    const rv = (eff && eff.rationale) || {};
    const content = (c) => Object.entries(c).map(([k, v]) => `<div class="ar-field"><div class="muted small">${esc(form[k] || k)}</div><div>${esc(typeof v === "object" ? JSON.stringify(v) : v)}</div></div>`).join("");
    modal(`<h2>${esc(t.emblem)} ${esc(t.name)}: ${esc(rnd.title)}</h2>
      ${t.submissions.map((x) => `<details ${x === sub ? "open" : ""}><summary>${x.kind === "reply" ? "Reply" : "Revision " + x.revision} · ${fmtTime(x.server_ts)} (server time)${x.complete ? "" : " · incomplete"}${x.hidden ? " · hidden" : ""}</summary>${content(x.content)}
        <div class="actions"><button class="btn ghost small" data-hide="${x.id}" data-on="${x.hidden ? 0 : 1}">${x.hidden ? "Unhide" : "Hide (inappropriate)"}</button><button class="btn ghost small" data-exc="${x.id}" data-on="${x.excerpt_approved ? 0 : 1}">${x.excerpt_approved ? "Withdraw excerpt" : "Allow excerpt on projector"}</button></div></details>`).join("")}
      ${eff ? `<h3>Score: ${eff.quality}/100 <span class="muted small">(${esc(eff.source)}${eff.source === "ai" && s.demo ? ", demo heuristic" : ""} · rubric v${eff.rubric_version || 1} · confidence ${esc(eff.confidence || "")})</span></h3>
        ${(eff.flags || []).length ? `<div class="ar-note">${eff.flags.map(esc).join("<br>")}</div>` : ""}
        <table class="ar-table small"><tr><th>Criterion</th><th>Score</th><th>Why</th><th>Override</th></tr>${eff.criteria.map((c) => `<tr><td>${esc(c.label)}</td><td>${c.score}/${c.points}</td><td>${esc(c.rationale || "")} ${(c.evidence || []).map((e) => `<span class="chip">${esc(e)}</span>`).join("")}</td><td><input type="number" step="0.5" min="0" max="${c.points}" data-ov="${c.key}" value="${c.score}" style="width:80px"></td></tr>`).join("")}</table>
        ${rv.strengths ? `<p class="small"><b>Strengths:</b> ${rv.strengths.map(esc).join("; ")}</p><p class="small"><b>Gaps:</b> ${(rv.gaps || []).map(esc).join("; ")}</p><p class="small"><b>One improvement:</b> ${esc(rv.improvement || "")}</p>` : ""}
        ${(rv.claims || []).length ? `<p class="small"><b>Claims:</b> ${rv.claims.map((c) => `<span class="claim claim-${c.type}">${esc(c.type)}</span> ${esc(c.text)}`).join(" · ")}</p>` : ""}
        ${rv.defensible_alternatives ? `<p class="small muted">Also defensible: ${esc(rv.defensible_alternatives)}</p>` : ""}
        ${ai && ai !== eff ? `<p class="muted small">AI score kept for audit: ${ai.quality}/100</p>` : ""}
        <div class="field"><label>Comment (shown to the team)</label><input type="text" id="ovC" value="${esc(eff.comment || "")}"></div>
        <div class="actions">${eff.source !== "instructor" ? `<button class="btn small" id="ovApprove">✓ Approve score</button>` : ""}<button class="btn ghost small" id="ovSave">Save override</button><button class="btn ghost small" id="ovRe">↻ Re-evaluate</button><button class="btn ghost small" data-close>Close</button></div>`
        : `<p class="muted">${scores.some((x) => x.status === "pending") ? "Evaluating…" : "No score yet."}</p><div class="actions"><button class="btn ghost small" id="ovRe">↻ Evaluate</button><button class="btn ghost small" data-close>Close</button></div>`}`);
    const done = async () => { closeModal(); await refreshHost(); };
    $$("[data-hide]").forEach((b) => (b.onclick = async () => { await api(`/api/arena/sessions/${s.id}/action`, { method: "POST", json: { action: "hide_submission", submission_id: b.dataset.hide, on: b.dataset.on === "1" } }); done(); }));
    $$("[data-exc]").forEach((b) => (b.onclick = async () => { await api(`/api/arena/sessions/${s.id}/action`, { method: "POST", json: { action: "approve_excerpt", submission_id: b.dataset.exc, on: b.dataset.on === "1" } }); done(); }));
    const ap = $("#ovApprove"); if (ap) ap.onclick = async () => { await api(`/api/arena/sessions/${s.id}/scores/${eff.id}/approve`, { method: "POST", json: { comment: $("#ovC").value } }); toast("Score approved."); done(); };
    const sv = $("#ovSave"); if (sv) sv.onclick = async () => {
      const crit = Object.fromEntries($$("[data-ov]").map((i) => [i.dataset.ov, Number(i.value)]));
      try { await api(`/api/arena/sessions/${s.id}/override`, { method: "POST", json: { submission_id: sub.id, criteria: crit, comment: $("#ovC").value } }); toast("Override saved. The AI score is kept in the audit trail."); done(); }
      catch (e) { toast(e.message, true); }
    };
    $("#ovRe").onclick = async () => { await api(`/api/arena/sessions/${s.id}/reevaluate`, { method: "POST", json: { submission_id: sub.id } }); toast("Re-evaluating…"); done(); };
  }

  function teamDialog(teamId) {
    const s = H.s, t = s.teams_detail.find((x) => x.id === teamId);
    const pu = Object.keys(t.powerups || {});
    modal(`<h2>${esc(t.emblem)} ${esc(t.name)}</h2>
      <p class="muted small">Team PIN <code>${t.pin}</code> (for extra devices or reconnecting). ${t.mission ? `Secret mission: <i>${esc(t.mission.text)}</i>.` : ""} ${pu.length ? `Power-ups used: ${pu.map(esc).join(", ")}.` : ""}</p>
      <h3>Bonus or penalty</h3>
      <div class="row"><div class="field"><label>Points</label><input type="number" id="bnP" min="-10" max="10" step="0.5" value="2"></div>
        <div class="field"><label>Type</label><select id="bnC"><option value="discretionary">Instructor bonus</option><option value="comeback">Comeback challenge (lower half only, max ${s.blueprint.settings.comeback_max})</option><option value="mission">Secret mission accomplished</option><option value="penalty">Penalty</option></select></div></div>
      <div class="field"><label>Reason (recorded in the audit trail)</label><input type="text" id="bnR"></div>
      <div class="actions"><button class="btn small" id="bnGo">Award</button>
        <button class="btn ghost small" id="tmRev">Request a revision</button>
        <button class="btn ghost small" id="tmSpot">🎤 60-second spotlight</button>
        <button class="btn ghost small" id="tmDq">${t.disqualified ? "Reinstate team" : "Pause / disqualify team"}</button>
        <button class="btn ghost small" data-close>Close</button></div>`);
    $("#bnGo").onclick = async () => {
      const p = Number($("#bnP").value), cat = $("#bnC").value;
      try { await api(`/api/arena/sessions/${s.id}/bonus`, { method: "POST", json: { team_id: t.id, points: cat === "penalty" ? -Math.abs(p) : p, reason: $("#bnR").value, category: cat } }); closeModal(); refreshHost(); }
      catch (e) { toast(e.message, true); }
    };
    $("#tmRev").onclick = () => { closeModal(); act("request_revision", { team_id: t.id }); };
    $("#tmSpot").onclick = () => { closeModal(); act("spotlight", { team_id: t.id, seconds: 60 }); };
    $("#tmDq").onclick = () => { if (!t.disqualified && !confirm("Pause this team? Their answers stop counting and they can't submit.")) return; closeModal(); act("disqualify_team", { team_id: t.id, on: !t.disqualified }); };
  }

  /* ---------------------------------------------------------------- projector */
  const P = { prev: null };
  async function viewScreen(sid, key) {
    document.body.classList.add("arena-screen");
    window.addEventListener("hashchange", function off() { document.body.classList.remove("arena-screen"); window.removeEventListener("hashchange", off); });
    const load = async () => { const d = await papi(`/api/arena/screen/${sid}?k=${encodeURIComponent(key)}`); drawScreen(d, sid, key); };
    try { await load(); } catch (e) { app.innerHTML = `<div class="ar-screen"><h1>${esc(e.message)}</h1></div>`; return; }
    startLive(sid, `?k=${encodeURIComponent(key)}`, load, "#scConn");
  }
  function drawScreen(d, sid, key) {
    const calm = d.calm, r = d.round, b = d.leaderboard;
    const rankChange = P.prev && P.prev.rev !== d.rev;
    P.prev = d;
    // big classes (25+ players): small tiles and a running count
    const many = d.teams.length > 24 ? "many" : "";
    const countLine = (inRound) => many ? `<div class="sc-count">${inRound ? `<b>${d.teams.filter((x) => x.status === "submitted").length}</b> of ${d.teams.length} submitted` : `<b>${d.teams.length}</b> joined`}</div>` : "";
    const tiles = d.teams.map((t) => `<div class="sc-tile sc-${t.status} ${t.disqualified ? "dq" : ""}" style="--c:${esc(t.color)}"><span class="sc-em">${esc(t.emblem)}</span><span class="sc-name">${esc(t.name)}</span><span class="sc-st">${STATUS[t.status] || ""}</span></div>`).join("");
    let main = "";
    if (d.status === "lobby" || (d.status === "live" && d.round_idx < 0)) {
      main = `<div class="sc-join"><div><div class="sc-label">Join the arena</div><div class="sc-code">${esc(d.code)}</div><div class="sc-url">${esc(localUrl(d.join_url))}</div></div>
        <img class="sc-qr" src="/api/arena/screen/${sid}/qr.svg?k=${encodeURIComponent(key)}" alt="QR code to join"></div>
        ${countLine(false)}
        <div class="sc-tiles ${many}">${tiles || `<div class="sc-empty">Waiting for players…</div>`}</div>`;
    } else if (d.status === "ended") {
      const top = (b && b.rows || []).filter((x) => !x.disqualified).slice(0, 3);
      main = `<div class="sc-podium ${calm ? "" : "anim"}">${[1, 0, 2].map((i) => top[i] ? `<div class="pod p${i + 1}"><div class="sc-em big">${esc(top[i].emblem)}</div><div class="sc-name">${esc(top[i].name)}</div><div class="pod-bar"><b>${i + 1}</b><span>${top[i].total} pts</span></div></div>` : "").join("")}</div>
        <div class="sc-awards">${(d.awards || []).map((a) => `<div class="sc-award"><b>${a.kind === "achievement" ? "🎖" : "🏆"} ${esc(a.title)}</b><span>${esc(a.team)}</span><small>${esc(a.why)}</small></div>`).join("")}</div>
        <p class="sc-reflect">${esc(d.reflection_prompt || "")}</p><p class="sc-small">${esc(d.disclaimer || "")}</p>`;
    } else {
      main = `${r && r.twist && d.timer.state === "open" ? `<div class="sc-twist ${calm ? "" : "anim"}"><div class="sc-label">⚡ Plot twist</div><h2>${esc(r.twist.title)}</h2><p>${esc(r.twist.description)}</p></div>` : ""}
        ${r ? `<div class="sc-round"><div class="sc-label">Round ${d.round_idx + 1} of ${d.rounds} · ${esc(r.letter)}. ${esc(r.mode_name)}${d.phase === "reply" ? " · Right of reply" : ""}</div><h2>${esc(r.title)}</h2><p>${esc(r.instructions)}</p>
          <div class="sc-rubric">${r.rubric.map((c) => `<span>${esc(c.label)} <b>${c.points}</b></span>`).join("")}${r.speed_bonus ? `<span>Speed bonus for valid answers <b>+5 max</b></span>` : ""}</div></div>` : ""}
        ${d.distribution ? distBars(d.distribution) : ""}
        ${d.simulation ? simTable(d.simulation, d.metric_labels) : ""}
        ${countLine(true)}
        <div class="sc-tiles ${many}">${tiles}</div>`;
    }
    const side = `${b ? `<div class="sc-board"><div class="sc-label">Leaderboard</div>${(b.rows || []).filter((x) => !x.disqualified).slice(0, 12).map((x) => `<div class="sc-row ${rankChange && !calm && x.movement ? "moved" : ""}"><span class="rk">${x.rank}</span><span class="nm">${esc(x.emblem)} ${esc(x.name)}${x.movement > 0 ? ` <i class="up">▲${x.movement}</i>` : x.movement < 0 ? ` <i class="down">▼${-x.movement}</i>` : ""}</span><span class="tt">${x.total}</span><span class="qs">Q ${x.quality} · S ${x.speed}${x.bonus ? ` · B ${x.bonus}` : ""}</span></div>`).join("")}${highlights(d)}</div>` : `<div class="sc-board hidden-board"><div class="sc-label">Leaderboard</div><p>Hidden until the reveal…</p></div>`}
      ${d.audience ? `<div class="sc-aud"><div class="sc-label">👏 Audience vote: ${esc(d.audience.category || "")}${d.audience.open ? " (open on your phones)" : ""}</div>${(d.audience.votes || []).map((v) => `<div>${esc(v.team)} <b>${v.votes}</b></div>`).join("")}</div>` : ""}
      <div class="sc-feed"><div class="sc-label">Activity</div>${(d.feed || []).slice(0, 7).map((f) => `<div><span class="t">${fmtTime(f.ts)}</span> ${esc(f.emblem || "")} <b>${esc(f.team)}</b> ${esc(f.text || "")}${f.excerpt ? `<div class="ex">“${esc(f.excerpt)}”</div>` : ""}</div>`).join("")}</div>`;
    app.innerHTML = `<div class="ar-screen ${calm ? "calm" : ""}">
      <header><div><div class="sc-title">${esc(d.title)}</div><div class="sc-sub">${esc(d.case_title)}</div></div><div class="sc-clock" id="scClock"></div><div id="scConn" class="conn"></div></header>
      <div class="sc-body"><main>${main}</main><aside>${side}</aside></div>
      ${d.spotlight ? `<div class="sc-spot"><div class="sc-label">🎤 60-second pitch</div><div class="sc-em big">${esc(d.spotlight.emblem)}</div><h2>${esc(d.spotlight.team)}</h2><div class="sc-spotclock" id="scSpot"></div></div>` : ""}
    </div>`;
    const offset = d.timer.server_now - Date.now() / 1000;
    timerLoop(() => {
      const el = $("#scClock"); if (!el) return;
      const rem = remainingOf(d.timer, offset);
      el.className = "sc-clock" + (rem !== null && rem < 30 ? " soon" : "") + (rem !== null && rem <= 0 ? " late" : "");
      el.textContent = rem === null ? (d.timer.state === "locked" ? "Locked" : d.timer.state === "revealed" ? "Results" : "") : rem <= 0 ? "Time" : mmss(rem) + (d.timer.state === "paused" ? " ⏸" : "");
      const sp = $("#scSpot"); if (sp && d.spotlight) { const x = d.spotlight.until - (Date.now() / 1000 + offset); sp.textContent = x > 0 ? mmss(x) : "Time!"; }
    });
  }
  function distBars(dist) {
    const bars = (o) => { const tot = Object.values(o).reduce((a, b) => a + b, 0) || 1; return Object.entries(o).map(([k, v]) => `<div class="sc-bar"><span>${esc(k)}</span><i style="width:${(v / tot) * 100}%"></i><b>${v}</b></div>`).join(""); };
    return `<div class="sc-dist"><div class="sc-label">Boardroom decisions</div>${bars(dist.first)}${Object.keys(dist.second || {}).length ? `<div class="sc-label">After reconsidering</div>${bars(dist.second)}` : ""}</div>`;
  }
  function simTable(rows, labels) {
    return `<div class="sc-sim"><div class="sc-label">Simulated consequences · not historical data</div><table><tr><th></th>${Object.values(labels).map((l) => `<th>${esc(l)}</th>`).join("")}</tr>${rows.map((r) => `<tr><td>${esc(r.emblem)} ${esc(r.team)}</td>${Object.keys(labels).map((k) => `<td class="${r.metrics[k] >= 100 ? "pos" : "neg"}">${r.metrics[k]}</td>`).join("")}</tr>`).join("")}</table></div>`;
  }
  function highlights(d) {
    const b = d.leaderboard; if (!b) return "";
    const last = (b.counted_rounds || []).slice(-1)[0];
    const h = last !== undefined ? b.highlights[last] || b.highlights[String(last)] : null;
    if (!h) return "";
    const name = (id) => { const t = d.teams.find((x) => x.id === id); return t ? `${esc(t.emblem)} ${esc(t.name)}` : ""; };
    const lab = { first_submission: "First submission", fastest_valid: "Fastest valid answer", quality_leader: "Quality leader", best_evidence: "Strongest evidence", most_feasible: "Most feasible plan", best_challenge: "Best challenge" };
    return `<div class="sc-hl">${Object.entries(lab).filter(([k]) => h[k]).map(([k, l]) => `<div><small>${l}</small> ${name(h[k])}</div>`).join("")}</div>`;
  }

  /* ---------------------------------------------------------------- team screen */
  const T = { code: null, token: null, d: null, formKey: null, saveT: null, pendingKey: null };
  const tokKey = (code) => `arena:${code}`;

  async function viewPlay(code) {
    document.body.classList.add("arena-play");
    window.addEventListener("hashchange", function off() { document.body.classList.remove("arena-play"); window.removeEventListener("hashchange", off); });
    code = (code || "").toUpperCase();
    T.code = code; T.token = code ? localStorage.getItem(tokKey(code)) : null; T.formKey = null;
    if (!code) return drawCodeEntry();
    if (T.token) {
      try { await loadPlay(); return; } catch (e) { if (e.status !== 401) { app.innerHTML = `<div class="card ar-play"><h2>${esc(e.message)}</h2><a class="btn" href="#/play">Try another code</a></div>`; return; } localStorage.removeItem(tokKey(code)); T.token = null; }
    }
    drawJoin();
  }
  function drawCodeEntry() {
    app.innerHTML = `<div class="card ar-play ar-joincard"><span class="arena-kicker">🏆 Case Arena</span><h1>Join your class game</h1>
      <div class="field"><label for="jcCode">Session code</label><input type="text" id="jcCode" autocomplete="off" autocapitalize="characters" maxlength="6" style="font-size:1.6rem;letter-spacing:.2em;text-transform:uppercase"></div>
      <button class="btn big" id="jcGo">Continue</button></div>`;
    $("#jcGo").onclick = () => { const c = $("#jcCode").value.trim().toUpperCase(); if (c) location.hash = `#/play/${c}`; };
    $("#jcCode").onkeydown = (e) => { if (e.key === "Enter") $("#jcGo").click(); };
  }
  async function drawJoin() {
    let L;
    try { L = await papi(`/api/arena/lookup/${T.code}`); } catch (e) { app.innerHTML = `<div class="card ar-play"><h2>${esc(e.message)}</h2><a class="btn" href="#/play">Enter another code</a></div>`; return; }
    if (L.play_mode === "individual") return drawJoinSolo(L);
    app.innerHTML = `<div class="card ar-play ar-joincard"><span class="arena-kicker">🏆 Case Arena · ${esc(L.case_title)}</span><h1>${esc(L.title)}</h1>
      ${L.full ? `<p class="ar-note">All team places are taken. Join an existing team with its PIN.</p>` : `
      <h3>Start a new team</h3>
      <div class="chips">${L.available_names.map((n) => `<button class="chip" data-name="${esc(n)}">${esc(n)}</button>`).join("")}</div>
      ${L.allow_custom_names ? `<div class="field" style="margin-top:10px"><label for="jnName">…or your own team name</label><input type="text" id="jnName" maxlength="40"></div>` : `<input type="hidden" id="jnName">`}`}
      ${L.multi_device && L.teams.length ? `<h3>Join a team that already exists</h3><div class="row"><div class="field"><label for="jnTeam">Team</label><select id="jnTeam"><option value="">Choose…</option>${L.teams.map((t) => `<option>${esc(t.name)}</option>`).join("")}</select></div><div class="field"><label for="jnPin">Team PIN</label><input type="text" id="jnPin" inputmode="numeric" maxlength="4"></div></div>` : ""}
      <div class="field"><label for="jnMember">Your first name <span class="hint">(optional, only your team and instructor see it)</span></label><input type="text" id="jnMember" maxlength="40"></div>
      <button class="btn big" id="jnGo">Join the arena</button><p class="muted small">${esc(L.privacy)}</p></div>`;
    let picked = "";
    $$("[data-name]").forEach((b) => (b.onclick = () => { picked = b.dataset.name; $$("[data-name]").forEach((x) => x.classList.toggle("on", x === b)); if ($("#jnName")) $("#jnName").value = ""; }));
    $("#jnGo").onclick = async (e) => {
      const existing = $("#jnTeam") && $("#jnTeam").value;
      const name = existing || ($("#jnName") && $("#jnName").value.trim()) || picked;
      if (!name) return toast("Choose a team name.", true);
      busy(e.target, true, "Joining…");
      try {
        const r = await papi("/api/arena/join", { method: "POST", json: { code: T.code, team_name: name, member_name: $("#jnMember").value, pin: existing ? $("#jnPin").value : "" } });
        localStorage.setItem(tokKey(T.code), r.token); T.token = r.token;
        if (r.created) toast(`Team created. Your team PIN is ${r.pin}: share it with teammates joining on other devices.`);
        await loadPlay();
      } catch (err) { busy(e.target, false); toast(err.message, true); }
    };
  }
  // Individual play: each student registers with their own name on their own phone.
  function drawJoinSolo(L) {
    app.innerHTML = `<div class="card ar-play ar-joincard"><span class="arena-kicker">🏆 Case Arena · ${esc(L.case_title)}</span><h1>${esc(L.title)}</h1>
      ${L.full ? `<p class="ar-note">This game is full (${L.max_players} students). If you already joined on another device, enter your name and PIN below.</p>` : `<p class="muted small">${L.players} of ${L.max_players} students have joined.</p>`}
      <div class="field"><label for="jnMember">Your name</label><input type="text" id="jnMember" maxlength="40" autocomplete="name" placeholder="e.g. Priya S."></div>
      <details ${L.full ? "open" : ""}><summary class="small">Joining again on another device?</summary>
        <div class="field"><label for="jnPin">Your 4-digit PIN <span class="hint">(shown at the top of your first screen)</span></label><input type="text" id="jnPin" inputmode="numeric" maxlength="4"></div></details>
      <button class="btn big" id="jnGo">Join the game</button>
      <p class="muted small">Your name is shown to your instructor and, on the leaderboard, to the class. It is kept for this game only.</p></div>`;
    $("#jnMember").focus();
    const go = async (e) => {
      const name = $("#jnMember").value.trim();
      if (!name) return toast("Type your name.", true);
      busy($("#jnGo"), true, "Joining…");
      try {
        const r = await papi("/api/arena/join", { method: "POST", json: { code: T.code, team_name: name, member_name: name, pin: $("#jnPin").value.trim() } });
        localStorage.setItem(tokKey(T.code), r.token); T.token = r.token;
        if (r.created) toast(`You're in! Your PIN is ${r.pin}: you'll need it only to continue on another device.`);
        await loadPlay();
      } catch (err) { busy($("#jnGo"), false); toast(err.message, true); }
    };
    $("#jnGo").onclick = go;
    $("#jnMember").onkeydown = (e) => { if (e.key === "Enter") go(e); };
  }

  // Fetch this phone's view. Two requests can finish out of order (a live refresh and one after a submission, say):
  // a response older than the view on screen is dropped, so the screen never goes back to an earlier state.
  async function refreshPlay(resetForm) {
    const d = await papi("/api/arena/play/state", {}, T.token);
    const cur = T.d && T.d.session;
    if (cur && d.session && cur.id === d.session.id && d.session.rev < cur.rev) return cur.rev;
    if (resetForm) T.formKey = null;
    T.d = d; drawPlay();
    return d.session.rev;
  }

  async function loadPlay() {
    const d = await papi("/api/arena/play/state", {}, T.token);
    T.d = d;
    drawPlay();
    if (!live || live.sid !== d.session.id) startLive(d.session.id, `?t=${encodeURIComponent(T.token)}`, async () => { const rev = await refreshPlay(); retryPending(); return rev; }, "#plConn", 600, 1500);
    retryPending();
  }

  function drawPlay() {
    const d = T.d;
    if (!$("#plShell")) {
      app.innerHTML = `<div class="ar-play" id="plShell"><div class="pl-head" id="plHead"></div><div id="plTimer" class="pl-timer"></div><div id="plRound"></div><div id="plForm"></div><div id="plSide"></div></div>`;
    }
    const t = d.team;
    $("#plHead").innerHTML = `<span class="ar-em" style="background:${esc(t.color)}">${esc(t.emblem)}</span><div><b>${esc(t.name)}</b><div class="muted small">PIN ${t.pin} · ${esc(d.session.case_title)}</div></div><span id="plConn" class="conn"></span>`;
    // round information (safe to redraw)
    const r = d.round;
    let roundHtml = "";
    if (d.session.status === "lobby" || (d.session.status === "live" && d.round_idx < 0)) {
      roundHtml = `<div class="card"><h2>You're in! 🎉</h2><p>Wait for your instructor to start the first round. Keep this page open.</p>${identityPicker(t)}</div>`;
    } else if (r) {
      roundHtml = `<div class="card pl-round"><div class="muted small">Round ${d.round_idx + 1} of ${d.session.rounds} · ${esc(r.letter)}. ${esc(r.mode_name)}${d.phase === "reply" ? " · Right of reply" : ""}</div><h2>${esc(r.title)}</h2><p>${esc(r.instructions)}</p>
        ${r.twist ? `<div class="pl-twist"><b>⚡ ${esc(r.twist.title)}</b><p>${esc(r.twist.description)}</p></div>` : ""}
        ${d.wildcard ? `<div class="pl-twist"><b>🃏 Wildcard</b><p>${esc(d.wildcard)}</p></div>` : ""}
        ${d.clue ? `<div class="tip">💡 Clue: ${esc(d.clue)}</div>` : ""}
        ${d.revision_requested ? `<div class="ar-note">Your instructor has asked for a revision. You may submit again.</div>` : ""}
        <details><summary>How you'll be scored</summary><ul class="small">${r.rubric.map((c) => `<li>${esc(c.label)}: <b>${c.points}</b></li>`).join("")}</ul>${r.speed_bonus ? `<p class="small">Speed bonus up to 5 points, only for complete answers that meet the quality threshold.</p>` : ""}</details>
        ${(d.evidence || []).length ? `<details><summary>Case evidence for this round</summary>${d.evidence.map((e) => `<div class="small"><span class="chip">${esc(e.id)}</span> ${esc(e.text)}</div>`).join("")}</details>` : ""}
        ${(d.roles || []).length ? `<details><summary>Team roles this round</summary>${d.roles.map((x) => `<div class="small">${esc(x.member)}: <b>${esc(x.role)}</b></div>`).join("")}</details>` : ""}
        ${d.previous_decision ? `<details open><summary>Your decision before the twist</summary>${fieldList(d.previous_decision)}</details>` : ""}
        ${d.rival ? `<details open><summary>Answer to challenge (${esc(d.rival.name)})</summary>${fieldList(d.rival.content)}</details>` : ""}
        ${(d.challenges_received || []).length ? `<details open><summary>Challenges to your answer</summary>${d.challenges_received.map((c) => `<div class="ar-item"><b>${esc(c.from)}</b>${fieldList(c.content)}</div>`).join("")}</details>` : ""}
        ${d.role ? `<div class="role-brief"><b>Your stakeholder: ${esc(d.role.stakeholder)}</b><p class="small">Objectives: ${esc(d.role.objectives)}</p><p class="small">Constraints: ${esc(d.role.constraints)}</p>${d.partner ? `<p class="small">You negotiate with <b>${esc(d.partner.name)}</b> (${esc(d.partner.stakeholder)}).</p>` : ""}</div>` : ""}
        ${d.consequence ? `<div class="pl-sim"><b>${esc(d.consequence.label)}</b>${d.shock ? `<p class="small">Shock: ${esc(d.shock.title)}. ${esc(d.shock.description)}</p>` : ""}${Object.entries(d.consequence.metrics).map(([k, v]) => `<div class="ar-bar"><span>${esc(d.model.metric_labels[k])}</span><i style="width:${Math.max(4, Math.min(100, v / 1.4))}%"></i><b>${v}</b></div>`).join("")}<p class="muted small">Model: ${(d.consequence.assumptions || []).map(esc).join(" ")}</p></div>` : ""}
      </div>`;
    }
    if (d.mission && d.session.status !== "ended") roundHtml += `<details class="card"><summary>🕵️ Your secret mission</summary><p>${esc(d.mission.text)}</p><p class="muted small">Keep it to your team. It's revealed in the debrief.</p></details>`;
    $("#plRound").innerHTML = roundHtml;
    bindIdentity();
    // form: only rebuilt when the round, stage or submission state changes, so typing is never interrupted
    const key = [d.round_idx, d.stage, d.session.status, (d.submissions || []).length, d.can_revise, d.timer.state, d.escape ? JSON.stringify(d.escape) : ""].join("|"); // not the drafting status: typing must never be interrupted
    if (key !== T.formKey) { T.formKey = key; drawForm(); }
    $("#plShell").dataset.rev = d.session.rev; // the game revision this screen shows (used by checks)
    drawSide();
    const offset = d.timer.server_now - Date.now() / 1000;
    timerLoop(() => {
      const el = $("#plTimer"); if (!el) return;
      const rem = remainingOf(d.timer, offset, d.extra_seconds || 0);
      el.className = "pl-timer" + (rem !== null && rem < 30 ? " soon" : "");
      el.innerHTML = rem === null ? "" : rem <= 0 ? "⏱ Time is up" : `⏱ ${mmss(rem)}${d.timer.state === "paused" ? " (paused)" : ""}${d.extra_seconds ? " <small>(+30s power-up)</small>" : ""}`;
    });
  }
  function identityPicker(t) {
    return `<details><summary>Customise your team</summary><div class="chips" id="idEm">${(meta && meta.emblems || ["🦅", "🐆", "🚀", "🦉", "🔥", "⭐", "🎯", "💡", "🛡️", "🤝"]).map((e) => `<button class="chip ${e === t.emblem ? "on" : ""}" data-em="${e}">${e}</button>`).join("")}</div>
      <div class="field"><label>Motto</label><input type="text" id="idMotto" maxlength="60" value="${esc(t.motto || "")}"></div><button class="btn ghost small" id="idSave">Save</button></details>`;
  }
  function bindIdentity() {
    const b = $("#idSave"); if (!b) return;
    let em = T.d.team.emblem;
    $$("[data-em]").forEach((x) => (x.onclick = () => { em = x.dataset.em; $$("[data-em]").forEach((y) => y.classList.toggle("on", y === x)); }));
    b.onclick = async () => { await papi("/api/arena/play/identity", { method: "PUT", json: { emblem: em, motto: $("#idMotto").value } }, T.token); toast("Saved."); };
  }
  const localDraftKey = () => `arena-draft:${T.code}:${T.d.round_idx}:${T.d.stage}`;

  function drawForm() {
    const d = T.d, el = $("#plForm");
    if (!d.round || !d.form || d.session.status !== "live") { el.innerHTML = ""; return; }
    if (d.escape) return drawEscape(el);
    const subs = d.submissions.filter((s) => (d.stage === "reply" ? s.kind === "reply" : s.kind === "official"));
    const last = subs[subs.length - 1];
    const closed = d.timer.state !== "open" && !d.revision_requested;
    const canSubmit = !closed && (!last || d.can_revise) && !d.team.disqualified;
    const local = JSON.parse(localStorage.getItem(localDraftKey()) || "null");
    // Same round and stage redrawn (e.g. timer opened or paused): keep what is on screen and where the cursor is.
    const here = `${d.round_idx}|${d.stage}`, onScreen = {};
    let focusKey = null, caret = null;
    if (T.formHere === here) {
      $$("[data-k]", el).forEach((i) => (onScreen[i.dataset.k] = i.value));
      $$("input[type=radio]:checked", el).forEach((i) => (onScreen[i.name.replace(/^fl_/, "")] = i.value));
      const al = {}; $$("[data-al]", el).forEach((i) => (al[i.dataset.al] = Number(i.value) || 0));
      if (Object.keys(al).length) onScreen.allocation = al;
      const a = document.activeElement;
      if (a && el.contains(a) && a.dataset.k) { focusKey = a.dataset.k; caret = a.selectionStart; }
    }
    T.formHere = here;
    const val = { ...(last ? last.content : {}), ...(d.draft || {}), ...(local && local.saved_at > (d.draft_saved_at || 0) ? local.content : {}), ...onScreen };
    const field = (f) => {
      const v = val[f.key];
      if (f.type === "confidence") return `<div class="field"><label>${esc(f.label)}</label><div class="seg">${["low", "medium", "high"].map((x) => `<label><input type="radio" name="fl_${f.key}" value="${x}" ${v === x ? "checked" : ""}> ${x}</label>`).join("")}</div></div>`;
      if (f.type === "option") return `<div class="field"><label>${esc(f.label)}</label><select data-k="${f.key}"><option value="">Choose…</option>${[...d.options, "Our own option"].map((o) => `<option ${v === o ? "selected" : ""}>${esc(o)}</option>`).join("")}</select></div>`;
      if (f.type === "allocation") {
        const a = v || {};
        return `<div class="field"><label>${esc(f.label)} <span class="hint" id="alSum"></span></label>${d.levers.map((lv) => `<div class="pl-lever"><span><b>${esc(lv.name)}</b><br><small class="muted">${esc(lv.description)}</small></span><input type="number" min="0" max="100" step="5" data-al="${lv.id}" value="${a[lv.id] || 0}">%</div>`).join("")}
          <details><summary class="small">How consequences are simulated</summary><p class="small muted">${(d.model.assumptions || []).map(esc).join(" ")}</p></details></div>`;
      }
      const input = f.type === "text" ? `<input type="text" data-k="${f.key}" maxlength="${f.max}" value="${esc(v || "")}">` : `<textarea data-k="${f.key}" maxlength="${f.max}" style="min-height:90px">${esc(v || "")}</textarea>`;
      return `<div class="field"><label>${esc(f.label)}${f.required ? "" : ' <span class="hint">(optional)</span>'}</label>${f.hint ? `<div class="hint">${esc(f.hint)}</div>` : ""}${input}<div class="hint cc" data-cc="${f.key}"></div></div>`;
    };
    el.innerHTML = `<div class="card pl-form">
      ${last ? `<div class="pl-receipt">✅ Submitted ${last.kind === "reply" ? "reply" : "revision " + last.revision} at <b>${fmtTime(last.server_ts)}</b> (server time)${last.complete ? "" : " · marked incomplete"}</div>` : ""}
      ${closed ? `<p class="muted">${d.timer.state === "paused" ? "The round is paused. Your draft is saved." : "Submissions are closed for this round."}</p>` : ""}
      <fieldset ${canSubmit ? "" : "disabled"}>${d.form.map(field).join("")}</fieldset>
      <div class="actions">${canSubmit ? `<button class="btn big" id="plSubmit">${last ? "Submit revision" : "Submit official answer"}</button>` : ""}<span class="muted small" id="plSaved"></span></div>
      <div id="plPending"></div></div>`;
    if (focusKey) { const f = el.querySelector(`[data-k="${focusKey}"]`); if (f && !f.disabled) { f.focus(); try { f.setSelectionRange(caret, caret); } catch (e) { /* not a text field */ } } }
    const collect = () => {
      const c = {};
      $$("[data-k]", el).forEach((i) => (c[i.dataset.k] = i.value));
      d.form.filter((f) => f.type === "confidence").forEach((f) => { const r = $(`[name=fl_${f.key}]:checked`, el); c[f.key] = r ? r.value : ""; });
      if (d.form.some((f) => f.type === "allocation")) { c.allocation = {}; $$("[data-al]", el).forEach((i) => (c.allocation[i.dataset.al] = Number(i.value) || 0)); }
      return c;
    };
    const counters = () => {
      d.form.forEach((f) => { const i = $(`[data-k="${f.key}"]`, el), cc = $(`[data-cc="${f.key}"]`, el); if (i && cc) { const n = i.value.length; cc.textContent = `${n}/${f.max}${f.min && n < f.min ? ` · at least ${f.min}` : ""}`; cc.classList.toggle("short", f.required && n < Math.max(1, f.min)); } });
      const sum = $("#alSum"); if (sum) { const tot = $$("[data-al]", el).reduce((a, i) => a + (Number(i.value) || 0), 0); sum.textContent = `${tot}% of 100%`; sum.style.color = tot === 100 ? "var(--success)" : "var(--destructive)"; }
    };
    counters();
    const autosave = () => {
      counters();
      const content = collect();
      localStorage.setItem(localDraftKey(), JSON.stringify({ content, saved_at: Date.now() / 1000 }));
      const note = (msg) => { const el2 = $("#plSaved"); if (el2) el2.textContent = msg; };
      note("Saving…");
      clearTimeout(T.saveT);
      T.saveT = setTimeout(async () => {
        if (T.d.round_idx !== d.round_idx || T.d.timer.state === "revealed") return; // round has moved on
        try { const r = await papi("/api/arena/play/draft", { method: "PUT", json: { round_idx: d.round_idx, content, stage: d.stage } }, T.token); note(`Draft saved ${fmtTime(r.saved_at)}`); }
        catch (e) { note(e.status ? "Draft kept on this device" : "Saved on this device; will sync when you're back online"); }
      }, 1200);
    };
    el.oninput = autosave; el.onchange = autosave;
    const sb = $("#plSubmit");
    if (sb) sb.onclick = async () => {
      const content = collect();
      const missing = d.form.filter((f) => f.required && f.type !== "allocation" && f.type !== "option" && f.type !== "confidence" && (content[f.key] || "").length < Math.max(1, f.min));
      if (missing.length && !confirm(`Some answers look incomplete (${missing.map((f) => f.label).join("; ")}). Incomplete answers can't earn the speed bonus. Submit anyway?`)) return;
      const pending = { round_idx: d.round_idx, stage: d.stage, content, client_key: uid() };
      clearTimeout(T.saveT); // the official answer supersedes any pending draft save
      localStorage.setItem(`arena-pending:${T.code}`, JSON.stringify(pending));
      busy(sb, true, "Submitting…");
      await sendPending(pending, sb);
    };
    showPending();
  }
  async function sendPending(p, btn) {
    try {
      const r = await papi("/api/arena/play/submit", { method: "POST", json: p }, T.token);
      localStorage.removeItem(`arena-pending:${T.code}`);
      localStorage.removeItem(`arena-draft:${T.code}:${p.round_idx}:${p.stage}`);
      toast(`Submitted at ${fmtTime(r.server_ts)} (server time).${r.missing && r.missing.length ? " Marked incomplete." : ""}`);
      await refreshPlay(true);
    } catch (e) {
      if (e.status && e.status < 500) { localStorage.removeItem(`arena-pending:${T.code}`); toast(e.message, true); if (btn) busy(btn, false); }
      else { toast("No connection. Your answer is saved on this device and will be sent automatically.", true); if (btn) busy(btn, false); showPending(); }
    }
  }
  function showPending() { const el = $("#plPending"); if (!el) return; const p = localStorage.getItem(`arena-pending:${T.code}`); el.innerHTML = p ? `<div class="ar-note">⏳ An answer is waiting to be sent. It will be sent automatically when the connection returns.</div>` : ""; }
  function retryPending() { const raw = localStorage.getItem(`arena-pending:${T.code}`); if (raw) sendPending(JSON.parse(raw)); }

  function drawEscape(el) {
    const d = T.d, e = d.escape;
    el.innerHTML = `<div class="card pl-form"><h3>🔐 Evidence Escape</h3>${e.finished ? `<div class="pl-receipt">✅ Escape submitted.</div>` : ""}
      ${e.puzzles.map((p) => `<div class="pl-puzzle ${p.locked ? "locked" : ""} ${p.solved ? "solved" : ""}"><div class="muted small">Puzzle ${p.idx + 1} · ${esc(p.kind.replace(/_/g, " "))}${p.inference ? " · inference" : ""}${p.attempts ? ` · ${p.attempts} attempt(s)` : ""}</div>
        ${p.locked ? `<p>🔒 Locked</p>` : `<p><b>${esc(p.prompt)}</b></p>${p.hint ? `<div class="tip">🔎 ${esc(p.hint)}</div>` : ""}
          ${p.done ? `<p class="small">${p.solved ? "✅" : "⏭"} ${esc(p.answer)}: ${esc(p.explanation)} ${(p.evidence || []).map((x) => `<span class="chip">${esc(x)}</span>`).join("")}</p>` :
            `<div class="pl-opts">${p.options.map((o, j) => `<button class="btn ghost" data-pz="${p.idx}" data-a="${j}">${esc(o)}</button>`).join("")}</div>${p.attempts >= 3 ? `<button class="btn ghost small" data-pz="${p.idx}" data-a="-1">Skip (0 points)</button>` : ""}`}`}</div>`).join("")}
      ${!e.finished && e.current > 0 ? `<button class="btn ghost small" id="pzFinish">Finish now</button>` : ""}</div>`;
    $$("[data-pz]", el).forEach((b) => (b.onclick = async () => {
      try {
        const r = await papi("/api/arena/play/puzzle", { method: "POST", json: { round_idx: d.round_idx, puzzle_idx: +b.dataset.pz, answer: +b.dataset.a } }, T.token);
        toast(r.correct ? "✅ Correct, next puzzle unlocked!" : r.skipped ? "Skipped." : "Not quite. Check the evidence and try again.", !r.correct && !r.skipped);
        await refreshPlay(true);
      } catch (err) { toast(err.message, true); }
    }));
    const f = $("#pzFinish"); if (f) f.onclick = async () => { if (!confirm("Finish the escape now? Unsolved puzzles score 0.")) return; await papi("/api/arena/play/finish-escape", { method: "POST" }, T.token); await refreshPlay(true); };
  }

  function drawSide() {
    const d = T.d;
    let h = "";
    if (d.vote2) h += `<div class="card"><h3>🗳 Second vote: reconsider your decision</h3>${distBars(d.vote2.distribution)}<div class="pl-opts">${[...d.options, "Our own option"].map((o) => `<button class="btn ${d.vote2.my_vote === o ? "" : "ghost"}" data-v2="${esc(o)}">${esc(o)}</button>`).join("")}</div><input type="text" id="v2Why" placeholder="Why? (optional, one sentence)"></div>`;
    if (d.audience) h += `<div class="card"><h3>👏 Audience vote: ${esc(d.audience.category)}</h3><p class="muted small">Separate from academic scores. You can't vote for your own team.</p><div class="pl-opts">${d.audience.teams.map((t) => `<button class="btn ${d.audience.my_vote === t.id ? "" : "ghost"}" data-av="${t.id}">${esc(t.emblem)} ${esc(t.name)}</button>`).join("")}</div></div>`;
    if ((d.powerups || []).length && d.session.status === "live") h += `<details class="card"><summary><b>⚡ Power-ups</b> <span class="muted small">(each once per game)</span></summary>${d.powerups.map((p) => `<div class="pl-pu"><button class="btn ghost small" data-pu="${p.key}" ${p.used ? "disabled" : ""}>${p.icon} ${esc(p.name)}${p.used ? " (used)" : ""}</button><span class="small muted">${esc(p.rule)}</span></div>`).join("")}</details>`;
    if ((d.results || []).length) h += `<div class="card"><h3>Your results</h3>${d.results.map((x) => resultCard(x)).join("")}</div>`;
    if (d.awards) h += `<div class="card"><h3>🏁 Final awards</h3>${d.awards.map((a) => `<div class="ar-award ${a.team_id === d.team.id ? "mine" : ""}"><b>${a.kind === "achievement" ? "🎖" : "🏆"} ${esc(a.title)}</b>: ${esc(a.team)}<div class="muted small">${esc(a.why)}</div></div>`).join("")}
      ${d.mission ? `<p class="small">🕵️ Your secret mission was: <i>${esc(d.mission.text)}</i></p>` : ""}<h3>Reflect as a team</h3><p class="quote">${esc(d.reflection_prompt)}</p><p class="muted small">${esc(d.disclaimer)}</p></div>`;
    if (d.leaderboard) h += `<div class="card"><h3>Leaderboard</h3>${boardTable(d.leaderboard)}</div>`;
    if ((d.shared_submissions || []).length) h += `<details class="card"><summary>Other teams' answers</summary>${d.shared_submissions.map((x) => `<div class="ar-item"><b>${esc(x.team)}</b>${Object.entries(x.content).map(([k, v]) => `<div class="small"><b>${esc(k)}</b>: ${esc(typeof v === "object" ? JSON.stringify(v) : v)}</div>`).join("")}</div>`).join("")}</details>`;
    $("#plSide").innerHTML = h;
    $$("[data-v2]").forEach((b) => (b.onclick = async () => { await papi("/api/arena/play/vote", { method: "POST", json: { kind: "decision2", target: b.dataset.v2, rationale: $("#v2Why").value } }, T.token); toast("Vote recorded."); }));
    $$("[data-av]").forEach((b) => (b.onclick = async () => { try { await papi("/api/arena/play/vote", { method: "POST", json: { kind: "audience", target: b.dataset.av } }, T.token); toast("Vote recorded."); } catch (e) { toast(e.message, true); } }));
    $$("[data-pu]").forEach((b) => (b.onclick = () => usePowerup(b.dataset.pu)));
  }
  function resultCard(x) {
    const s = x.score;
    if (!s) return `<div class="ar-item"><b>${esc(x.title)}</b>: no answer</div>`;
    if (s.status !== "ready") return `<div class="ar-item"><b>${esc(x.title)}</b>: ${s.status === "pending" ? "being scored…" : "awaiting your instructor"}</div>`;
    return `<div class="ar-item"><b>${esc(x.title)}</b>: <b>${s.quality}</b>/100 <span class="muted small">${s.approved ? "confirmed by your instructor" : "provisional"}</span>
      <div class="small">${(s.criteria || []).map((c) => `${esc(c.label)} ${c.score}/${c.points}`).join(" · ")}</div>
      ${s.feedback_held ? `<p class="muted small">Written feedback will appear once your instructor has reviewed it.</p>` : `${s.strengths && s.strengths.length ? `<p class="small">👍 ${s.strengths.map(esc).join(" ")}</p>` : ""}${s.gaps && s.gaps.length ? `<p class="small">🔧 ${s.gaps.map(esc).join(" ")}</p>` : ""}${s.improvement ? `<p class="small">➡️ ${esc(s.improvement)}</p>` : ""}${s.instructor_comment ? `<p class="small">💬 ${esc(s.instructor_comment)}</p>` : ""}`}</div>`;
  }
  async function usePowerup(kind) {
    const d = T.d, pu = d.powerups.find((p) => p.key === kind);
    let body = { kind };
    if (kind === "rebuttal") {
      const teams = (d.leaderboard && d.leaderboard.rows || []).filter((r) => r.team_id !== d.team.id);
      const target = prompt(`Which team's claim? Type its name:\n${teams.map((t) => t.name).join(", ")}`);
      const t = teams.find((x) => target && x.name.toLowerCase() === target.trim().toLowerCase());
      if (!t) return toast("Type a team name from the list.", true);
      const claim = prompt("Their claim you challenge:"); const ev = prompt("Your evidence (e.g. E4: …):");
      if (!claim || !ev) return;
      body = { kind, target_team: t.team_id, claim, evidence: ev };
    } else if (!confirm(`${pu.name}: ${pu.rule}\n\nUse it now?`)) return;
    try {
      const r = await papi("/api/arena/play/powerup", { method: "POST", json: body }, T.token);
      toast(r.clue ? `💡 ${r.clue}` : r.hint ? `🔎 ${r.hint}` : r.wildcard ? `🔄 New wildcard: ${r.wildcard}` : r.extra_seconds ? "⏱ 30 extra seconds for your team." : "Sent to your instructor.");
      await refreshPlay(true);
    } catch (e) { toast(e.message, true); }
  }

  return { viewSetup, viewHost, viewScreen, viewPlay, viewGames, viewRankings, boardTable };
})();
window.Arena = Arena;
