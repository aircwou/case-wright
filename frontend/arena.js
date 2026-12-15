/* Case Arena: live team competition from a finished case.
   Views: games list (#/arena), set-up (#/case/{id}/arena), game plan + host console (#/arena/{sid}), rankings,
   projector (#/arena/{sid}/screen?k=…) and the team screen (#/play/{CODE}, no account). Live updates come over a
   WebSocket that only announces a new revision; each view then fetches its own data. If the socket drops we poll,
   and team answers are kept locally until the server confirms them.
   Presentation rules for all four modes: tokens only (arena.css), team = colour + shape + name, status = icon + word,
   announcements through a polite live region at round changes and at 1 minute / 10 seconds, never every tick. */
"use strict";

const Arena = (() => {
  let meta = null;
  let live = null; // {ws, poll, sid, onChange, rev, alive, last}
  let tick = null;

  const STATUS = { not_started: "Not started", drafting: "Drafting", submitted: "Submitted", locked: "Locked", waiting: "Waiting" };
  const fmtTime = (t) => (t ? new Date(t * 1000).toLocaleTimeString(undefined, { hour: "2-digit", minute: "2-digit", second: "2-digit" }) : "");
  const hm = (t) => (t ? new Date(t * 1000).toLocaleTimeString(undefined, { hour: "2-digit", minute: "2-digit" }) : "");
  const mmss = (s) => { s = Math.max(0, Math.ceil(s)); return `${Math.floor(s / 60)}:${String(s % 60).padStart(2, "0")}`; };
  const uid = () => (crypto.randomUUID ? crypto.randomUUID().replace(/-/g, "") : Date.now().toString(36) + Math.random().toString(36).slice(2));
  const ordinal = (n) => { const v = n % 100; return n + (["th", "st", "nd", "rd"][(v - 20) % 10] || ["th", "st", "nd", "rd"][v] || "th"); };
  const plural = (n, one, many) => `${n} ${n === 1 ? one : many || one + "s"}`;

  async function getMeta() { if (!meta) meta = await api("/api/arena/meta"); return meta; }

  /* ---------------------------------------------------------------- shared presentation helpers */
  const ico = (n, c = "") => `<svg class="icon${c ? " " + c : ""}" aria-hidden="true"><use href="/static/icons.svg#i-${n}"/></svg>`;
  const SHAPES = ["circle", "square", "triangle", "diamond", "hexagon", "pentagon"];
  const hashOf = (s) => { let h = 2166136261; for (const c of String(s ?? "")) { h ^= c.charCodeAt(0); h = Math.imul(h, 16777619) >>> 0; } h ^= h >>> 15; h = Math.imul(h, 2246822519) >>> 0; h ^= h >>> 13; return h >>> 0; };
  // A team is always colour + shape + name. The glyph is keyed on the name so every screen shows the same one.
  const glyph = (name) => { const h = hashOf(name); return `<span class="tg tc-${(h % 6) + 1}" aria-hidden="true">${ico(SHAPES[(h >>> 8) % 6])}</span>`; };
  // The emblem is the emoji a team may choose: decoration only, the name is always written out.
  const who = (name, emblem, withEmblem) => `${glyph(name)}${withEmblem && emblem ? `<span class="tem" aria-hidden="true">${esc(emblem)}</span>` : ""}<span class="tn">${esc(name)}</span>`;
  const mv = (n) => (n > 0 ? `<span class="mv up">${ico("arrow-up")}<span>up ${n}</span></span>` : n < 0 ? `<span class="mv down">${ico("arrow-down")}<span>down ${-n}</span></span>` : "");

  const TEAM_STATE = { not_started: ["neutral", "circle"], drafting: ["warn", "edit"], submitted: ["ready", "check-circle"], locked: ["neutral", "lock"], waiting: ["queued", "clock"] };
  const stChip = (st) => { const [c, i] = TEAM_STATE[st] || ["neutral", "circle"]; return `<span class="status ${c}">${ico(i)}${esc(STATUS[st] || st)}</span>`; };
  const ROUND_STATE = { idle: ["neutral", "circle", "Not released"], open: ["running", "play", "Open for answers"], paused: ["warn", "pause", "Paused"], locked: ["neutral", "lock", "Locked"], revealed: ["ready", "check-circle", "Results shown"] };
  const rsChip = (st) => { const [c, i, l] = ROUND_STATE[st] || ["neutral", "circle", st]; return `<span class="status ${c}">${ico(i)}${esc(l)}</span>`; };
  const STATUS_LABEL = { generating: "Drafting the game…", setup: "Ready for you to review", lobby: "Open: students joining", live: "Live", ended: "Finished", failed: "Couldn't draft" };
  // Game status badge: icon and word, never colour alone. Live gets the pulsing dot.
  const badge = (s) => {
    if (s === "live") return `<span class="status running"><span class="live-dot" aria-hidden="true"></span>Live</span>`;
    const m = { generating: ["queued", "refresh", "Drafting"], setup: ["warn", "edit", "Needs review"], lobby: ["running", "users", "Open for students"], ended: ["ready", "check-circle", "Finished"], failed: ["failed", "alert-triangle", "Failed"] }[s] || ["neutral", "circle", s];
    return `<span class="status ${m[0]}">${ico(m[1])}${esc(m[2])}</span>`;
  };

  /* Announcements: UI.announce when the design system is loaded, otherwise our own polite region. */
  let liveEl = null;
  function say(msg) {
    if (window.UI && typeof UI.announce === "function") return UI.announce(msg);
    if (!liveEl || !liveEl.isConnected) { liveEl = document.createElement("div"); liveEl.className = "sr-only"; liveEl.setAttribute("role", "status"); liveEl.setAttribute("aria-live", "polite"); document.body.appendChild(liveEl); }
    liveEl.textContent = ""; setTimeout(() => { liveEl.textContent = msg; }, 60);
  }
  // Fires once when the clock crosses 60 s, 10 s and 0 (an edge, so redraws and ticks never repeat it).
  const TW = {};
  function thresholds(ns, key, rem) {
    const w = TW[ns] && TW[ns].key === key ? TW[ns] : (TW[ns] = { key, prev: null });
    if (rem !== null && w.prev !== null) for (const [t, msg] of [[60, "One minute left"], [10, "Ten seconds left"], [0, "Time is up"]]) if (w.prev > t && rem <= t) say(msg);
    w.prev = rem;
  }
  // How the clock looks and reads: icon + words, never colour alone.
  function clockState(rem, state) {
    if (rem === null) return state === "locked" ? { k: "locked", icon: "lock", text: "", label: "Submissions locked" } : state === "revealed" ? { k: "done", icon: "check-circle", text: "", label: "Results" } : { k: "idle", icon: "", text: "", label: "" };
    if (state === "paused") return { k: "paused", icon: "pause", text: mmss(rem), label: "Paused" };
    if (rem <= 0) return { k: "late", icon: "alert-circle", text: "0:00", label: "Time is up" };
    if (rem <= 60) return { k: "soon", icon: "alert-triangle", text: mmss(rem), label: "Last minute" };
    return { k: "ok", icon: "clock", text: mmss(rem), label: "" };
  }
  const clockHtml = (c) => `${c.icon ? ico(c.icon) : ""}${c.text ? `<span class="tm">${c.text}</span>` : ""}${c.label ? `<span class="tl">${esc(c.label)}</span>` : ""}`;

  /* Focus survives a redraw: remember what had it, put it back afterwards. */
  function focusKey(el) {
    if (!el || el === document.body || !app.contains(el)) return "";
    if (el.id) return "#" + el.id;
    for (const a of el.attributes) if (a.name.startsWith("data-")) return `[${a.name}="${CSS.escape(a.value)}"]`;
    return "";
  }
  const refocus = (key) => { if (!key) return; const el = $(key); if (el && !el.disabled) el.focus({ preventScroll: true }); };
  const openIds = () => new Set($$("#app details[id][open]").map((d) => d.id));
  const reopen = (ids) => ids.forEach((id) => { const d = document.getElementById(id); if (d) d.open = true; });

  /* Dialogs: native <dialog>, so focus is trapped and Escape works. Confirmations go through UI.confirm. */
  let curDlg = null;
  function openDlg(html, wide) {
    const fk = focusKey(document.activeElement);
    const d = document.createElement("dialog");
    d.className = "modal-card ar-dialog" + (wide ? " wide" : "");
    d.innerHTML = html;
    const h = d.querySelector("h2"); if (h) { h.id = "ardh" + uid().slice(0, 6); d.setAttribute("aria-labelledby", h.id); }
    d.addEventListener("click", (e) => { if (e.target.closest("[data-close]")) d.close(); });
    d.addEventListener("close", () => { d.remove(); if (curDlg === d) curDlg = null; refocus(fk); });
    document.body.appendChild(d); d.showModal(); curDlg = d;
    return d;
  }
  const closeDlg = () => { if (curDlg) curDlg.close(); };
  function confirmDlg(o) {
    if (window.UI && typeof UI.confirm === "function") return UI.confirm(o);
    return Promise.resolve(window.confirm(`${o.title}\n${o.body || ""}`));
  }
  // A small form in a dialog: resolves to {id: value} or null. Replaces the browser's prompt().
  function formDlg({ title, intro = "", fields, ok = "Save" }) {
    return new Promise((res) => {
      const d = openDlg(`<h2>${esc(title)}</h2>${intro ? `<p class="muted">${esc(intro)}</p>` : ""}<form novalidate>
        ${fields.map((f) => `<div class="field"><label for="fd-${f.id}">${esc(f.label)}</label>${f.type === "select"
          ? `<select id="fd-${f.id}" aria-describedby="fe-${f.id}">${f.options.map((o) => `<option>${esc(o)}</option>`).join("")}</select>`
          : `<input type="text" id="fd-${f.id}" value="${esc(f.value || "")}" maxlength="${f.max || 200}" aria-describedby="fe-${f.id}">`}
          <div class="field-error" id="fe-${f.id}"></div></div>`).join("")}
        <div class="actions"><button type="button" class="btn ghost" data-close>Cancel</button><button class="btn">${esc(ok)}</button></div></form>`);
      let val = null;
      $("form", d).onsubmit = (e) => {
        e.preventDefault();
        const out = {}; let bad = null;
        for (const f of fields) {
          const v = $(`#fd-${f.id}`, d).value.trim(); out[f.id] = v;
          const er = $(`#fe-${f.id}`, d); er.textContent = f.required && !v ? `Enter ${f.label.toLowerCase()}.` : "";
          if (er.textContent && !bad) bad = f;
        }
        if (bad) { $(`#fd-${bad.id}`, d).setAttribute("aria-invalid", "true"); $(`#fd-${bad.id}`, d).focus(); return; }
        val = out; d.close();
      };
      d.addEventListener("close", () => res(val));
    });
  }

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
  function startLive(sid, query, onChange, indicator, spread = 0, gap = 0, compact = false) {
    stopLive();
    const L = { sid, rev: null, alive: false, last: Date.now(), closed: false, busy: false, again: false, done: 0, everAlive: false, prevAlive: false, onState: null };
    live = L;
    const mark = () => {
      const el = indicator && $(indicator);
      if (L.alive !== L.prevAlive) {
        // say it once when the link drops and once when it returns, not on every refresh
        if (L.alive) { if (L.everAlive) say("Live again."); L.everAlive = true; } else if (L.everAlive) say("Connection lost. Reconnecting.");
        L.prevAlive = L.alive;
        if (L.onState) L.onState(L.alive);
      }
      if (!el) return;
      el.className = "conn ar-conn " + (L.alive ? "on" : "off");
      const sync = compact ? "" : ` · last sync ${fmtTime(L.last / 1000)}`;
      el.innerHTML = L.alive ? `<span class="live-dot" aria-hidden="true"></span>Live${sync}` : `${ico("alert-triangle")}Reconnecting${sync}`;
    };
    L.mark = mark;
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

  /* ---------------------------------------------------------------- games list (instructor portal) */
  async function viewGames() {
    const games = await api("/api/arena/sessions");
    app.innerHTML = `<header class="page-hero"><h1>Case Arena</h1>
        <p>Every case you write gets a game for your students. Review a drafted game, open it, then share the code or QR code. Rankings stay here after the game ends.</p>
        <div class="hero-actions"><button class="btn" id="arNew">${ico("plus")}New game</button></div></header>
      ${games.length ? `<section class="card ar-list" aria-label="Your games">${games.map((g) => `<div class="case-item">
          <div><a href="#/arena/${g.id}">${esc(g.case_title || g.title)}</a>
            <div class="muted small">${when(g.created_at)} · ${g.play_mode === "individual" ? "individual play" : plural(g.teams, "team")} · ${g.players} of ${g.max_players} joined${g.leader ? ` · leading: ${esc(g.leader.name)} (${g.leader.total})` : ""}${g.status === "lobby" || g.status === "live" ? ` · code <b>${esc(g.code)}</b>` : ""}</div></div>
          ${badge(g.status)}
          ${g.status === "setup" ? `<a class="btn small" href="#/arena/${g.id}">Review and open</a>` : ""}${g.players ? `<a class="btn ghost small" href="#/arena/${g.id}/rankings">Rankings</a>` : ""}</div>`).join("")}</section>`
        : `<div class="card empty">${ico("trophy")}<h2>No games yet</h2><p>Write a case and a game is drafted for it automatically, or start one from a case you already have.</p><button class="btn" id="arNew2">${ico("plus")}New game from a case</button></div>`}`;
    const start = (e) => newGame(e.currentTarget);
    $("#arNew").onclick = start; if ($("#arNew2")) $("#arNew2").onclick = start;
  }
  // New game always starts from a case: pick one, then choose the format on its set-up page.
  async function newGame(btn) {
    busy(btn, true, "Loading cases…");
    let cases = [];
    try { cases = (await api("/api/cases")).filter((c) => c.status === "ready"); } catch (e) { busy(btn, false); return toast(e.message, true); }
    busy(btn, false);
    if (!cases.length) return openDlg(`<h2>No finished cases yet</h2><p>A game is built from a finished case. Create a case first, then come back.</p><div class="actions"><button class="btn ghost" data-close>Close</button><a class="btn" href="#/new" data-close>New case</a></div>`);
    const d = openDlg(`<h2>Which case is the game about?</h2><form novalidate><fieldset class="ar-pick"><legend class="sr-only">Cases</legend>
      ${cases.map((c, i) => `<label class="check-row"><input type="radio" name="nc" value="${c.id}" ${i === 0 ? "checked" : ""}><span>${esc(c.title)}</span></label>`).join("")}</fieldset>
      <div class="actions"><button type="button" class="btn ghost" data-close>Cancel</button><button class="btn">Continue</button></div></form>`);
    $("form", d).onsubmit = (e) => { e.preventDefault(); const v = $("input[name=nc]:checked", d); if (v) { d.close(); location.hash = `#/case/${v.value}/arena`; } };
  }

  /* ---------------------------------------------------------------- set-up landing for one case */
  async function viewSetup(caseId) {
    const [c, sessions, m, presets] = await Promise.all([api(`/api/cases/${caseId}`), api(`/api/cases/${caseId}/arena`), getMeta(), api("/api/arena/presets")]);
    if (c.status !== "ready") { app.innerHTML = `<div class="card"><h2>This case isn't ready yet</h2><p class="muted">A game can be built once the case is finished.</p><a class="btn" href="#/case/${c.id}">Back to the case</a></div>`; return; }
    app.innerHTML = `
      <nav aria-label="Breadcrumb"><ol class="crumbs"><li><a href="#/arena">Case Arena</a></li><li><a href="#/case/${c.id}">${esc(c.title)}</a></li><li aria-current="page">New game</li></ol></nav>
      <header class="page-hero"><h1>Turn this case into a live class game</h1>
        <p>Casewright reads the case (its dilemma, facts, stakeholders and options) and proposes a game plan for up to 100 students, playing individually or in teams. You review and approve it before students join with a code or QR code.</p></header>
      <section class="card ar-hero" aria-labelledby="arFmtH"><h2 id="arFmtH">Choose a format</h2>
        <div class="field"><label for="arPreset">Format</label>
          <select id="arPreset"><option value="">Let Casewright recommend a format</option>
            ${Object.entries(m.presets).map(([k, p]) => `<option value="${k}">${esc(p.name)} (${esc(p.duration)})</option>`).join("")}
            ${presets.mine.length ? `<optgroup label="My presets">${presets.mine.map((p) => `<option value="mine:${p.id}">${esc(p.name)}</option>`).join("")}</optgroup>` : ""}
          </select></div>
        <div class="ar-presets">${Object.entries(m.presets).map(([k, p]) => `<button type="button" class="tile" data-pick="${k}" aria-pressed="false"><strong>${esc(p.name)}</strong><span class="small">${esc(p.duration)}</span><span class="small">${esc(p.description)}</span></button>`).join("")}</div>
        <div class="actions"><button class="btn" id="arGo">${ico("sparkles")}Design the game</button>
          ${m.demo ? `<span class="muted small">Demo mode: the game plan and scores come from rules, not AI.</span>` : ""}</div>
      </section>
      <h2>Games for this case</h2>
      ${sessions.length ? `<div class="card">${sessions.map((s) => `<div class="case-item"><div><a href="#/arena/${s.id}">${esc(s.title)}</a>
          <div class="muted small">${when(s.created_at)}${s.auto ? " · drafted automatically with the case" : ""} · ${s.play_mode === "individual" ? `individual play, up to ${s.max_players} students` : plural(s.teams, "team")} · ${s.players} joined${s.status === "lobby" || s.status === "live" ? ` · code ${esc(s.code)}` : ""}</div></div>
          ${badge(s.status)}${s.status === "setup" ? `<a class="btn small" href="#/arena/${s.id}">Review and open</a>` : ""}${s.players ? `<a class="btn ghost small" href="#/arena/${s.id}/rankings">Rankings</a>` : ""}
          <button class="btn ghost danger small" data-del="${s.id}">${ico("trash")}Delete<span class="sr-only"> ${esc(s.title)}</span></button></div>`).join("")}</div>` : `<div class="card empty"><p>No games for this case yet.</p></div>`}`;
    const sel = $("#arPreset");
    const sync = () => $$("[data-pick]").forEach((b) => b.setAttribute("aria-pressed", String(b.dataset.pick === sel.value)));
    sel.onchange = sync;
    $$("[data-pick]").forEach((b) => (b.onclick = () => { sel.value = sel.value === b.dataset.pick ? "" : b.dataset.pick; sync(); }));
    $("#arGo").onclick = async (e) => {
      const btn = e.currentTarget;
      busy(btn, true, "Designing…");
      const v = sel.value;
      try {
        const s = await api(`/api/cases/${c.id}/arena`, { method: "POST", json: v.startsWith("mine:") ? { preset_id: v.slice(5) } : { preset: v || null } });
        location.hash = `#/arena/${s.id}`;
      } catch (err) { busy(btn, false); toast(err.message, true); }
    };
    $$("[data-del]").forEach((b) => (b.onclick = async () => {
      if (!(await confirmDlg({ title: "Delete this game?", body: "The game and all its results are removed. This can't be undone.", confirmLabel: "Delete game", danger: true }))) return;
      await api(`/api/arena/sessions/${b.dataset.del}`, { method: "DELETE" }); viewSetup(caseId);
    }));
  }

  /* ---------------------------------------------------------------- rankings (instructor portal) */
  async function viewRankings(sid) {
    const [r, host] = await Promise.all([api(`/api/arena/sessions/${sid}/rankings`), api(`/api/arena/sessions/${sid}`).catch(() => null)]);
    const solo = r.play_mode === "individual";
    const played = r.rounds.slice(0, r.played);
    const ranked = r.rows.filter((x) => x.rank && !x.disqualified);
    const tied = new Set(); // rows sharing a total with another row: the server breaks the tie on quality, then who joined first
    ranked.forEach((x) => { if (ranked.some((y) => y !== x && y.total === x.total)) tied.add(x.team_id); });
    const top = ranked.filter((x) => x.rank <= 3 && x.total > 0).slice(0, 3);
    const awards = host && host.status === "ended" ? host.awards || [] : [];
    const summary = `${r.case_title || r.title}: ${top.map((x) => `${ordinal(x.rank)} ${x.name} (${x.total})`).join(", ") || "no scores yet"}`;
    app.innerHTML = `<nav aria-label="Breadcrumb" class="no-print"><ol class="crumbs"><li><a href="#/arena">Case Arena</a></li><li><a href="#/arena/${sid}">${esc(r.case_title || r.title)}</a></li><li aria-current="page">Rankings</li></ol></nav>
      <header class="case-head"><div><h1>Rankings</h1>
        <p class="muted" style="margin:0">${badge(r.status)} ${plural(r.players, "student")}${solo ? "" : ` in ${plural(r.rows.length, "team")}`} · ${r.played} of ${r.rounds.length} rounds played${r.status !== "ended" ? " · includes rounds not yet shown to the class" : ""}</p></div>
        <div class="toolbar no-print"><a class="btn ghost small" href="/api/arena/sessions/${sid}/export.csv?kind=results">${ico("download")}Download CSV</a><button class="btn ghost small" id="rkCopy">${ico("copy")}Copy summary</button><button class="btn ghost small" id="rkPrint">${ico("printer")}Print</button></div></header>
      ${top.length ? `<ol class="ar-podium" aria-label="Top ${top.length}">${top.map((x) => `<li class="pod p${x.rank}"><span class="pod-rank">${ordinal(x.rank)}</span><span class="pod-name">${who(x.name, x.emblem, true)}</span><span class="pod-pts tnum">${x.total} pts</span>${tied.has(x.team_id) ? `<span class="status warn">${ico("info")}Tied on points</span>` : ""}</li>`).join("")}</ol>` : ""}
      ${awards.length ? `<section class="card" aria-labelledby="rkAw"><h2 id="rkAw">Awards</h2><ul class="ar-awards">${awards.map((a) => `<li>${ico(a.kind === "achievement" ? "star" : "trophy")}<div><b>${esc(a.title)}</b>: ${esc(a.team)}<div class="muted small">${esc(a.why)}</div></div></li>`).join("")}</ul></section>` : ""}
      <section class="card"><div class="field no-print"><label for="rkFind">Find a ${solo ? "student" : "team or student"}</label><input type="search" id="rkFind" autocomplete="off"></div>
        <div class="table-wrap" tabindex="0" role="region" aria-label="Full ranking, scrolls sideways if it is wide"><table class="data ar-rank"><caption>Full ranking after ${r.played} of ${r.rounds.length} rounds. Quality is out of 100 per round.</caption><thead><tr><th scope="col" class="num">Rank</th><th scope="col">${solo ? "Student" : "Team"}</th>${played.map((x, i) => `<th scope="col" class="num" title="${esc(x.title)}">R${i + 1}</th>`).join("")}<th scope="col" class="num">Quality</th><th scope="col" class="num">Speed</th><th scope="col" class="num">Bonus</th><th scope="col" class="num">Total</th></tr></thead><tbody>
        ${r.rows.map((x) => `<tr data-find="${esc((x.name + " " + x.members.join(" ")).toLowerCase())}" class="${x.disqualified ? "dq" : ""}"><td class="num">${x.disqualified ? "Out" : x.rank ? `<b>${ordinal(x.rank)}</b>` : "–"}</td>
          <td><span class="who">${who(x.name, x.emblem, true)}</span>${!solo && x.members.length ? `<div class="muted small">${x.members.map(esc).join(", ")}</div>` : ""}${x.disqualified ? ` <span class="status failed">${ico("alert-triangle")}Disqualified</span>` : ""}${tied.has(x.team_id) ? ` <span class="status warn">${ico("info")}Tied on points</span>` : ""}</td>
          ${played.map((_, i) => `<td class="num">${x.rounds[i] == null ? "–" : x.rounds[i]}</td>`).join("")}
          <td class="num">${x.quality}</td><td class="num">${x.speed}</td><td class="num">${x.bonus}</td><td class="num"><b>${x.total}</b></td></tr>`).join("") || `<tr><td colspan="${6 + played.length}" class="muted">Nobody has joined yet.</td></tr>`}</tbody></table></div>
        <p class="muted small">Quality is out of 100 per round; speed points go only to complete answers above the quality threshold. When two rows tie on total points, the one with the higher quality score is ranked first, then whoever joined first. ${esc(r.disclaimer)}</p></section>`;
    $("#rkFind").oninput = (e) => { const q = e.target.value.trim().toLowerCase(); $$("[data-find]").forEach((tr) => (tr.hidden = !!q && !tr.dataset.find.includes(q))); };
    $("#rkPrint").onclick = () => window.print();
    $("#rkCopy").onclick = async () => { try { await navigator.clipboard.writeText(summary); toast("Summary copied."); } catch { toast("Couldn't copy. Select the text in the table instead.", true); } };
  }

  /* ---------------------------------------------------------------- host: game plan editor + console */
  const H = { s: null, bp: null, dirty: false, step: "teams", ann: null, acting: false, refocus: "" };

  async function viewHost(sid) {
    await getMeta();
    H.s = await api(`/api/arena/sessions/${sid}`);
    H.bp = H.s.blueprint; H.dirty = false; H.step = "teams"; H.ann = null;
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
      app.innerHTML = `<div class="card arena-wait" role="status"><span class="spinner dark" aria-hidden="true"></span><h2>Designing your Case Arena…</h2><p class="muted">Reading the case, its evidence and stakeholders to propose rounds, twists, puzzles and a simulation model. This usually takes under a minute. You can leave this page; the game will be in your list.</p><span id="arConn" class="conn"></span></div>`;
      return;
    }
    if (s.status === "failed") {
      app.innerHTML = `<div class="card"><div class="callout danger" role="alert">${ico("alert-triangle")}<div><b>The game couldn't be designed.</b><p>${esc(s.error || "Something went wrong while designing the game.")}</p></div></div><div class="actions"><button class="btn" id="arRetry">Try again</button> <a class="btn ghost" href="#/case/${s.case_id}/arena">Back</a></div></div>`;
      $("#arRetry").onclick = async () => { await api(`/api/arena/sessions/${s.id}/regenerate`, { method: "POST", json: {} }); viewHost(s.id); };
      return;
    }
    if (s.status === "setup") return drawPlan();
    drawConsole();
  }

  /* ---- game plan editor: four steps (Teams, Rounds, Scoring, Review). All four panels are on the page; one shows. */
  const STEPS = [["teams", "Teams"], ["rounds", "Rounds"], ["scoring", "Scoring"], ["review", "Review"]];
  const rubricSum = (crit) => crit.reduce((a, c) => a + Number(c.points || 0), 0);

  function localProblems() {
    const out = [], bp = H.bp, st = bp.settings, m = meta;
    [...new Set(bp.rounds.map((r) => r.rubric))].forEach((k) => { const sum = rubricSum(bp.rubrics[k]); if (sum !== 100) out.push({ step: "scoring", msg: `The ${k} rubric adds up to ${sum}; it must add up to 100.` }); });
    bp.rounds.forEach((r, i) => { if (!(r.minutes >= 1 && r.minutes <= 60)) out.push({ step: "rounds", msg: `Round ${i + 1} needs between 1 and 60 minutes.` }); });
    if (!(st.max_players >= 2 && st.max_players <= m.max_players)) out.push({ step: "teams", msg: `Class size must be between 2 and ${m.max_players}.` });
    if (st.play_mode !== "individual" && !(st.teams >= 2 && st.teams <= Math.min(m.max_teams, st.max_players))) out.push({ step: "teams", msg: `Teams must be between 2 and ${Math.min(m.max_teams, st.max_players)}.` });
    return out;
  }

  function drawPlan() {
    const s = H.s, bp = H.bp, m = meta;
    const twOpt = (sel) => bp.twists.map((t) => `<option value="${t.id}" ${t.id === sel ? "selected" : ""}>${esc(t.title)}${t.approved ? "" : " (not approved)"}</option>`).join("");
    const wcOpt = (sel) => bp.wildcards.map((w) => `<option value="${w.id}" ${w.id === sel ? "selected" : ""}>${esc(w.text)}</option>`).join("");
    const nR = bp.rounds.length;
    const roundCard = (r, i) => `
      <fieldset class="ar-round" data-i="${i}"><legend class="sr-only">Round ${i + 1}: ${esc(r.title)}</legend>
        <div class="ar-round-head"><span class="ar-letter" aria-hidden="true">${m.modes[r.mode].letter}</span><h3>Round ${i + 1}: ${esc(m.modes[r.mode].name)}</h3>
          <span class="psec-tools"><button type="button" class="btn ghost small icon-only" data-up="${i}" aria-label="Move round ${i + 1} up" ${i === 0 ? "disabled" : ""}>${ico("arrow-up")}</button><button type="button" class="btn ghost small icon-only" data-down="${i}" aria-label="Move round ${i + 1} down" ${i === nR - 1 ? "disabled" : ""}>${ico("arrow-down")}</button><button type="button" class="btn ghost small icon-only" data-rm="${i}" aria-label="Remove round ${i + 1}">${ico("x")}</button></span></div>
        <p class="muted small">${esc(m.modes[r.mode].purpose)}</p>
        <div class="row"><div class="field" style="flex:3"><label for="rd${i}t">Title</label><input type="text" id="rd${i}t" data-f="title" value="${esc(r.title)}"></div>
          <div class="field" style="flex:1"><label for="rd${i}m">Minutes</label><input type="number" inputmode="numeric" min="1" max="60" id="rd${i}m" data-f="minutes" value="${r.minutes}" aria-describedby="rd${i}me"><div class="field-error" id="rd${i}me"></div></div></div>
        <div class="field"><label for="rd${i}i">Instructions teams will see</label><textarea id="rd${i}i" data-f="instructions" style="min-height:90px">${esc(r.instructions)}</textarea></div>
        <div class="row ar-opts">
          <label class="check-row"><input type="checkbox" data-f="speed_bonus" ${r.speed_bonus ? "checked" : ""}> Speed bonus (valid answers only)</label>
          <div class="field"><label for="rd${i}r">Revisions</label><select id="rd${i}r" data-f="revisions"><option value="" ${r.revisions === null || r.revisions === undefined ? "selected" : ""}>Session default</option><option value="1" ${r.revisions === true ? "selected" : ""}>Allowed</option><option value="0" ${r.revisions === false ? "selected" : ""}>One answer only</option></select></div>
          <div class="field"><label for="rd${i}k">Rubric</label><select id="rd${i}k" data-f="rubric">${Object.keys(m.rubrics).map((k) => `<option ${r.rubric === k ? "selected" : ""}>${k}</option>`).join("")}</select></div>
          ${r.mode === "plot_twist" ? `<div class="field"><label for="rd${i}w">Twist</label><select id="rd${i}w" data-f="twist_id">${twOpt(r.twist_id)}</select></div>` : ""}
          ${r.mode === "wildcard" ? `<div class="field"><label for="rd${i}c">Wildcard</label><select id="rd${i}c" data-f="wildcard_id">${wcOpt(r.wildcard_id)}</select></div>` : ""}
          ${r.mode === "challenge" ? `<div class="field"><label for="rd${i}p">Reply minutes</label><input type="number" inputmode="numeric" min="1" max="20" id="rd${i}p" data-f="reply_minutes" value="${r.reply_minutes || 4}"></div>` : ""}
        </div>
        <div class="muted small">Evidence teams may use: ${(r.evidence || []).map((e) => `<span class="chip">${esc(e)}</span>`).join(" ") || "all of the case"}${r.clue ? ` · Clue: ${esc(r.clue)}` : ""}</div>
      </fieldset>`;
    const rubric = (k) => {
      const crit = bp.rubrics[k], sum = rubricSum(crit);
      return `<fieldset class="ar-rubric" data-rubric="${k}"><legend><span class="ar-rname">${esc(k)}</span> <span class="status ${sum === 100 ? "ready" : "failed"}" data-sum="${k}">${sum === 100 ? ico("check-circle") : ico("alert-triangle")}${sum} / 100</span></legend>
        ${crit.map((c, j) => `<div class="ar-crit"><label for="rk-${k}-${j}">${esc(c.label)}</label>
          <input type="range" min="0" max="100" step="1" value="${c.points}" data-rks="${k}" data-rj="${j}" aria-label="${esc(c.label)} points (slider)">
          <input type="number" inputmode="numeric" min="0" max="100" id="rk-${k}-${j}" data-rk="${k}" data-rj="${j}" value="${c.points}" aria-describedby="rkm-${k}"></div>`).join("")}
        <div class="field-error ar-sum-msg ${sum === 100 ? "ok" : ""}" id="rkm-${k}" data-summsg="${k}">${sumMsg(sum)}</div></fieldset>`;
    };
    const usedKinds = [...new Set(bp.rounds.map((r) => r.rubric))];
    const st = bp.settings, ex = bp.extract || {};
    const needsMarket = bp.rounds.some((r) => r.mode === "market_shock"), needsEscape = bp.rounds.some((r) => r.mode === "escape"),
      needsRoles = bp.rounds.some((r) => r.mode === "negotiation"), needsTwist = bp.rounds.some((r) => r.mode === "plot_twist");
    const solo = st.play_mode === "individual";
    const SW = [["allow_custom_names", "Teams may choose their own name"], ["multi_device", "Several devices per team (join with team PIN)"], ["revisions", "Allow revisions before the deadline"], ["leaderboard_to_teams", "Show the leaderboard on team screens"], ["share_submissions", "Teams see other teams' answers after reveal"], ["anonymous_review", "Anonymous Challenge Arena reviews"], ["show_excerpts", "Projector may show excerpts you approve"], ["powerups", "Power-ups"], ["audience_vote", "Audience vote"], ["missions", "Secret missions"], ["streaks", "Momentum bonus for consecutive strong rounds"], ["roles_rotation", "Rotate team roles each round"], ["calm", "Calm, low-distraction projector"]]
      .filter(([k]) => !solo || !["allow_custom_names", "multi_device", "roles_rotation"].includes(k));
    const sw = ([k, l]) => `<label class="check-row"><input type="checkbox" data-set="${k}" ${st[k] ? "checked" : ""}> ${l}</label>`;
    const teamSw = SW.filter(([k]) => ["allow_custom_names", "multi_device"].includes(k)), advSw = SW.filter(([k]) => !["allow_custom_names", "multi_device"].includes(k));
    const maxTeams = Math.min(m.max_teams, st.max_players);
    app.innerHTML = `
      <nav aria-label="Breadcrumb"><ol class="crumbs"><li><a href="#/arena">Case Arena</a></li><li><a href="#/case/${s.case_id}/arena">${esc(s.case_title)}</a></li><li aria-current="page">Game plan</li></ol></nav>
      <header class="case-head"><div><h1>${esc(s.title)}</h1>
        <p class="muted" style="margin:0">Nothing is shown to students until you open the lobby. Edit any wording, timing or scoring; approve the twist and simulation assumptions.</p></div>
        <div class="toolbar"><span id="arSaved" class="muted small" role="status"></span><button class="btn ghost" id="arSave">Save</button><button class="btn ghost" id="arPreset">Save as my preset</button></div></header>
      <div id="arProblems" role="status"></div>
      <ol class="steps ar-steps" aria-label="Set-up steps">${STEPS.map(([k, l], i) => `<li class="step"><button type="button" class="ar-stepbtn" data-step="${k}"><b>${i + 1}</b>${l}</button></li>`).join("")}</ol>

      <section class="ar-panel" data-panel="teams" aria-labelledby="hTeams">
        <h2 id="hTeams" tabindex="-1">Teams</h2>
        <div class="card">
          <div class="field"><label for="arMode">How students play</label><select id="arMode">${Object.entries(m.play_modes).map(([k, l]) => `<option value="${k}" ${st.play_mode === k ? "selected" : ""}>${esc(l)}</option>`).join("")}</select></div>
          <div class="row"><div class="field"><label for="arMax">Class size (students)</label><input type="number" inputmode="numeric" id="arMax" min="2" max="${m.max_players}" value="${st.max_players}" aria-describedby="arMaxE"><div class="field-error" id="arMaxE"></div></div>
          ${solo ? `<div class="field"><label>Places</label><div class="muted" style="padding-top:8px">One per student (${st.max_players})</div></div>` : `<div class="field"><label for="arTeams">Number of teams</label><input type="number" inputmode="numeric" id="arTeams" min="2" max="${maxTeams}" value="${st.teams}" aria-describedby="arTeamsE"><div class="field-error" id="arTeamsE"></div></div>`}</div>
          ${solo ? "" : `<div class="field"><label for="arNames">Team names <span class="hint">(one per line; teams pick from these)</span></label><textarea id="arNames" style="min-height:120px">${esc(st.team_names.join("\n"))}</textarea></div>`}
          ${teamSw.map(sw).join("")}
        </div>
        <details id="arAdv"><summary>Advanced options <span class="muted small">(leaderboard, power-ups, votes, projector)</span></summary>${advSw.map(sw).join("")}</details>
      </section>

      <section class="ar-panel" data-panel="rounds" aria-labelledby="hRounds" hidden>
        <h2 id="hRounds" tabindex="-1">Rounds</h2>
        <div class="card ar-rec"><b>Recommended format: ${esc(m.presets[bp.recommended_preset]?.name || bp.recommended_preset)}</b> <span class="muted">${esc(bp.recommendation_reason || "")}</span>
          <div class="chips" style="margin-top:8px" role="group" aria-label="Formats">${Object.entries(m.presets).map(([k, p]) => `<button type="button" class="chip" data-preset="${k}" aria-pressed="${bp.preset === k}">${esc(p.name)}</button>`).join("")}</div></div>
        ${bp.rounds.map(roundCard).join("")}
        <div class="actions"><div class="field" style="margin:0"><label for="arAddMode" class="sr-only">Round type</label><select id="arAddMode">${Object.entries(m.modes).map(([k, v]) => `<option value="${k}">${v.letter}. ${esc(v.name)}</option>`).join("")}</select></div><button type="button" class="btn ghost" id="arAdd">${ico("plus")}Add round</button></div>
        ${needsTwist ? `<h2>Plot twists <span class="muted small">(hypothetical; approve before play)</span></h2>${bp.twists.map((t, i) => `<div class="ar-item"><div class="row"><div class="field"><label for="tw${i}t">Twist title</label><input type="text" id="tw${i}t" data-tw="${i}" data-k="title" value="${esc(t.title)}"></div><label class="check-row"><input type="checkbox" data-tw="${i}" data-k="approved" ${t.approved ? "checked" : ""}> Approved</label></div><label for="tw${i}d" class="sr-only">Twist description</label><textarea id="tw${i}d" data-tw="${i}" data-k="description" style="min-height:70px">${esc(t.description)}</textarea></div>`).join("")}` : ""}
        ${needsMarket ? `<h2>Market Shock model <span class="muted small">(index points per 10% of budget; shown to students)</span></h2>
          <div class="ar-item"><div class="table-wrap" tabindex="0" role="region" aria-label="Effect of each lever, scrolls sideways if it is wide"><table class="data ar-model"><caption class="sr-only">Effect of each lever on each metric</caption><tr><th scope="col">Lever</th>${Object.values(m.metrics).map((x) => `<th scope="col">${esc(x)}</th>`).join("")}</tr>
          ${bp.market.levers.map((lv, i) => `<tr><td><input type="text" data-lv="${i}" data-k="name" value="${esc(lv.name)}" aria-label="Lever ${i + 1} name"></td>${Object.keys(m.metrics).map((k) => `<td><input type="number" min="-10" max="10" data-lv="${i}" data-e="${k}" value="${lv.effects[k]}" aria-label="${esc(lv.name)}: effect on ${esc(m.metrics[k])}"></td>`).join("")}</tr>`).join("")}
          <tr><td><b>Shock:</b> <input type="text" data-shock="title" value="${esc(bp.market.shock.title)}" aria-label="Shock title"></td>${Object.keys(m.metrics).map((k) => `<td><input type="number" min="-25" max="25" data-se="${k}" value="${bp.market.shock.effects[k]}" aria-label="Shock effect on ${esc(m.metrics[k])}"></td>`).join("")}</tr></table></div>
          <label for="arShockD" class="sr-only">Shock description</label><textarea id="arShockD" data-shock="description" style="min-height:60px">${esc(bp.market.shock.description)}</textarea>
          <div class="field"><label for="arAssump">Stated assumptions (one per line)</label><textarea id="arAssump" style="min-height:80px">${esc((bp.market.assumptions || []).join("\n"))}</textarea></div>
          <label class="check-row"><input type="checkbox" id="arMktOk" ${bp.market.approved ? "checked" : ""}> I approve this simulation model and its assumptions</label></div>` : ""}
        ${needsEscape ? `<h2>Evidence Escape puzzles</h2>${bp.puzzles.map((p, i) => `<fieldset class="ar-item"><legend class="muted small">${esc(p.kind.replace(/_/g, " "))}${p.inference ? " · inference" : ""} · ${(p.evidence || []).join(", ")}</legend><label for="pz${i}p" class="sr-only">Puzzle ${i + 1} question</label><input type="text" id="pz${i}p" data-pz="${i}" data-k="prompt" value="${esc(p.prompt)}">
            <div role="radiogroup" aria-label="Correct answer for puzzle ${i + 1}">${p.options.map((o, j) => `<label class="check-row"><input type="radio" name="pz${i}" data-pz="${i}" data-ans="${j}" ${j === p.answer_index ? "checked" : ""}> ${esc(o)}</label>`).join("")}</div><div class="muted small">Explanation: ${esc(p.explanation)}</div></fieldset>`).join("")}` : ""}
        ${needsRoles ? `<h2>Negotiation roles</h2>${bp.roles.map((r) => `<div class="ar-item"><b>${esc(r.stakeholder)}</b><div class="small">Objectives: ${esc(r.objectives)}</div><div class="small muted">Constraints: ${esc(r.constraints)}</div></div>`).join("")}` : ""}
      </section>

      <section class="ar-panel" data-panel="scoring" aria-labelledby="hScoring" hidden>
        <h2 id="hScoring" tabindex="-1">Scoring</h2>
        <div class="card"><p class="muted">Quality is out of 100 per round. Each rubric's weights must add up to exactly 100. Drag a slider or type a number.</p>${usedKinds.map(rubric).join("")}</div>
        <div class="card"><h3>Speed bonus</h3><p class="muted small">A speed bonus is added separately, only for complete answers that score at least the quality threshold.</p>
          <div class="row"><div class="field"><label for="arThr">Quality threshold (0 to 100)</label><input type="number" inputmode="numeric" id="arThr" min="0" max="100" value="${st.quality_threshold}"></div>
          <div class="field"><label for="arSpd">Max speed bonus (0 to 5)</label><input type="number" inputmode="numeric" id="arSpd" min="0" max="5" value="${st.speed_max}"></div></div></div>
      </section>

      <section class="ar-panel" data-panel="review" aria-labelledby="hReview" hidden>
        <h2 id="hReview" tabindex="-1">Review and open</h2>
        <div id="arReview"></div>
        <details id="arFound"><summary>What Casewright found in the case <span class="muted small">(instructor only)</span></summary>
          <p class="small"><b>Dilemma:</b> ${esc(ex.dilemma || "")}</p><p class="small"><b>Decision authority:</b> ${esc(ex.decision_authority || "")} · <b>Deadline:</b> ${esc(ex.deadline || "")}</p>
          <p class="small"><b>Options:</b></p><ul class="small">${(ex.options || []).map((o) => `<li>${esc(o.name)}${o.origin === "student_possibility" ? " <i>(possible student idea)</i>" : ""}</li>`).join("")}</ul>
          <p class="small"><b>Constraints:</b> ${esc((ex.constraints || []).join("; "))}</p><p class="small"><b>Ethical tensions:</b> ${esc((ex.ethical_tensions || []).join("; "))}</p></details>
        <div class="actions"><button class="btn" id="arOpen">${ico("play")}Approve and open lobby</button><span class="muted small">Students can join as soon as the lobby opens.</span></div>
      </section>

      <div class="ar-stepnav actions no-print"><button type="button" class="btn ghost" id="arBack">${ico("chevron-left")}Back</button><button type="button" class="btn" id="arNext">Next${ico("chevron-right")}</button></div>`;

    function sumMsg(sum) { return sum === 100 ? `${ico("check-circle")}Adds up to 100.` : sum < 100 ? `${ico("alert-triangle")}Add ${100 - sum} more point${100 - sum === 1 ? "" : "s"}: the weights must add up to 100.` : `${ico("alert-triangle")}Remove ${sum - 100} point${sum - 100 === 1 ? "" : "s"}: the weights must add up to 100.`; }

    const showStep = (k, focus) => {
      H.step = k;
      const idx = STEPS.findIndex(([x]) => x === k);
      $$("[data-panel]").forEach((p) => (p.hidden = p.dataset.panel !== k));
      $$("[data-step]").forEach((b, i) => {
        const on = b.dataset.step === k;
        b.parentElement.className = "step" + (on ? " on" : i < idx ? " done" : "");
        if (on) b.setAttribute("aria-current", "step"); else b.removeAttribute("aria-current");
      });
      $("#arBack").hidden = idx === 0; $("#arNext").hidden = idx === STEPS.length - 1;
      if (k === "review") renderReview();
      if (focus) { const h = $(`[data-panel="${k}"] h2`); if (h) { h.focus({ preventScroll: true }); h.scrollIntoView({ block: "start" }); } }
    };
    const renderReview = () => {
      const lp = localProblems(), srv = s.problems || [];
      const used = [...new Set(bp.rounds.map((r) => r.rubric))];
      const mins = bp.rounds.reduce((a, r) => a + Number(r.minutes || 0), 0);
      $("#arReview").innerHTML = `
        ${lp.length ? `<div class="callout danger" role="alert">${ico("alert-triangle")}<div><b>Fix these before you open the lobby</b><ul>${lp.map((p) => `<li>${esc(p.msg)} <button type="button" class="linkbtn" data-fix="${p.step}">Go to ${p.step}</button></li>`).join("")}</ul></div></div>` : `<div class="callout success">${ico("check-circle")}<div>Everything you can check here looks right.</div></div>`}
        <div class="card"><dl class="ar-dl">
          <dt>Players</dt><dd>${solo ? `Individual play, up to ${st.max_players} students` : `${plural(st.teams, "team")} for up to ${st.max_players} students`}</dd>
          <dt>Rounds</dt><dd>${plural(bp.rounds.length, "round")}, about ${mins} minutes<ol class="small">${bp.rounds.map((r) => `<li>${esc(r.title)} (${r.minutes} min)</li>`).join("")}</ol></dd>
          <dt>Scoring</dt><dd>${used.map((k) => { const sum = rubricSum(bp.rubrics[k]); return `<span class="status ${sum === 100 ? "ready" : "failed"}">${ico(sum === 100 ? "check-circle" : "alert-triangle")}${esc(k)} ${sum}/100</span>`; }).join(" ")}<div class="small muted">Speed bonus up to ${st.speed_max}, for answers scoring at least ${st.quality_threshold}.</div></dd>
          ${needsTwist ? `<dt>Plot twists</dt><dd>${bp.twists.every((t) => t.approved) ? `<span class="status ready">${ico("check-circle")}All approved</span>` : `<span class="status warn">${ico("alert-triangle")}${bp.twists.filter((t) => !t.approved).length} not approved yet</span>`}</dd>` : ""}
          ${needsMarket ? `<dt>Simulation model</dt><dd>${bp.market.approved ? `<span class="status ready">${ico("check-circle")}Approved</span>` : `<span class="status warn">${ico("alert-triangle")}Not approved yet</span>`}</dd>` : ""}
        </dl></div>`;
      showProblems(srv);
      $$("[data-fix]").forEach((b) => (b.onclick = () => showStep(b.dataset.fix, true)));
    };
    showProblems(s.problems);
    $$("[data-step]").forEach((b) => (b.onclick = () => showStep(b.dataset.step, true)));
    $("#arBack").onclick = () => showStep(STEPS[Math.max(0, STEPS.findIndex(([x]) => x === H.step) - 1)][0], true);
    $("#arNext").onclick = () => showStep(STEPS[Math.min(STEPS.length - 1, STEPS.findIndex(([x]) => x === H.step) + 1)][0], true);
    showStep(H.step, false);
    if (H.refocus) { refocus(H.refocus); H.refocus = ""; }

    const touch = () => { H.dirty = true; $("#arSaved").textContent = "Unsaved changes"; };
    const fieldErr = (inp, errId, msg) => { const e = $("#" + errId); if (e) e.innerHTML = msg ? ico("alert-triangle") + esc(msg) : ""; if (msg) inp.setAttribute("aria-invalid", "true"); else inp.removeAttribute("aria-invalid"); };
    $$(".ar-round").forEach((el) => {
      const r = bp.rounds[+el.dataset.i];
      $$("[data-f]", el).forEach((inp) => (inp.oninput = inp.onchange = () => {
        const f = inp.dataset.f;
        if (f === "speed_bonus") r[f] = inp.checked;
        else if (f === "minutes" || f === "reply_minutes") r[f] = Number(inp.value);
        else if (f === "revisions") r[f] = inp.value === "" ? null : inp.value === "1";
        else r[f] = inp.value;
        if (f === "minutes") fieldErr(inp, `rd${el.dataset.i}me`, r.minutes >= 1 && r.minutes <= 60 ? "" : "Enter 1 to 60 minutes.");
        touch();
      }));
    });
    const move = (i, d, dir) => { const j = i + d; if (j < 0 || j >= bp.rounds.length) return; [bp.rounds[i], bp.rounds[j]] = [bp.rounds[j], bp.rounds[i]]; H.refocus = `[data-${dir}="${j}"]:not(:disabled)`; drawPlan(); touch(); say(`Round moved to position ${j + 1}.`); };
    $$("[data-up]").forEach((b) => (b.onclick = () => move(+b.dataset.up, -1, "up")));
    $$("[data-down]").forEach((b) => (b.onclick = () => move(+b.dataset.down, 1, "down")));
    $$("[data-rm]").forEach((b) => (b.onclick = () => { if (bp.rounds.length < 2) return toast("Keep at least one round.", true); bp.rounds.splice(+b.dataset.rm, 1); drawPlan(); touch(); say("Round removed."); }));
    $("#arAdd").onclick = () => {
      const mode = $("#arAddMode").value, mm = m.modes[mode], t = (bp.content && bp.content.round_texts || {})[mode] || {};
      bp.rounds.push({ id: uid().slice(0, 8), mode, title: t.title || mm.name, purpose: t.purpose || mm.purpose, instructions: t.instructions || mm.purpose,
        evidence: t.evidence || [], clue: t.clue || "", prep: t.prep || "", minutes: mm.minutes, speed_bonus: mm.speed, revisions: null, rubric: mm.rubric,
        twist_id: mode === "plot_twist" ? (bp.twists[0] || {}).id : undefined, wildcard_id: mode === "wildcard" ? (bp.wildcards[0] || {}).id : undefined, reply_minutes: mode === "challenge" ? 4 : undefined });
      H.refocus = `[data-up="${bp.rounds.length - 1}"]`; drawPlan(); touch(); say("Round added.");
    };
    $$("[data-tw]").forEach((inp) => (inp.oninput = inp.onchange = () => { const t = bp.twists[+inp.dataset.tw]; t[inp.dataset.k] = inp.type === "checkbox" ? inp.checked : inp.value; touch(); }));
    $$("[data-lv]").forEach((inp) => (inp.oninput = () => { const lv = bp.market.levers[+inp.dataset.lv]; if (inp.dataset.e) lv.effects[inp.dataset.e] = Number(inp.value); else lv[inp.dataset.k] = inp.value; bp.market.approved = false; const ok = $("#arMktOk"); if (ok) ok.checked = false; touch(); }));
    $$("[data-se]").forEach((inp) => (inp.oninput = () => { bp.market.shock.effects[inp.dataset.se] = Number(inp.value); touch(); }));
    $$("[data-shock]").forEach((inp) => (inp.oninput = () => { bp.market.shock[inp.dataset.shock] = inp.value; touch(); }));
    if ($("#arAssump")) $("#arAssump").oninput = (e) => { bp.market.assumptions = e.target.value.split("\n").map((x) => x.trim()).filter(Boolean); touch(); };
    if ($("#arMktOk")) $("#arMktOk").onchange = (e) => { bp.market.approved = e.target.checked; touch(); };
    $$("[data-pz]").forEach((inp) => (inp.oninput = inp.onchange = () => { const p = bp.puzzles[+inp.dataset.pz]; if (inp.dataset.ans !== undefined) p.answer_index = +inp.dataset.ans; else p[inp.dataset.k] = inp.value; touch(); }));
    // rubric weights: the slider and the number box are two views of one value; the total is live
    const sums = {};
    const setWeight = (k, j, v, from) => {
      v = Math.max(0, Math.min(100, Math.round(Number(v) || 0)));
      bp.rubrics[k][j].points = v;
      const num = $(`[data-rk="${k}"][data-rj="${j}"]`), rng = $(`[data-rks="${k}"][data-rj="${j}"]`);
      if (from !== "num") num.value = v; if (from !== "rng") rng.value = v;
      const sum = rubricSum(bp.rubrics[k]), pill = $(`[data-sum="${k}"]`), msg = $(`[data-summsg="${k}"]`), ok = sum === 100;
      pill.innerHTML = `${ico(ok ? "check-circle" : "alert-triangle")}${sum} / 100`; pill.className = "status " + (ok ? "ready" : "failed");
      msg.innerHTML = sumMsg(sum); msg.className = "field-error ar-sum-msg" + (ok ? " ok" : "");
      $$(`[data-rk="${k}"]`).forEach((n) => (ok ? n.removeAttribute("aria-invalid") : n.setAttribute("aria-invalid", "true")));
      if (sums[k] !== ok) { sums[k] = ok; say(ok ? `${k} rubric adds up to 100.` : `${k} rubric adds up to ${sum}; it needs to be 100.`); }
      touch();
    };
    $$("[data-rk]").forEach((inp) => { sums[inp.dataset.rk] = rubricSum(bp.rubrics[inp.dataset.rk]) === 100; inp.oninput = () => setWeight(inp.dataset.rk, +inp.dataset.rj, inp.value, "num"); });
    $$("[data-rks]").forEach((inp) => (inp.oninput = () => setWeight(inp.dataset.rks, +inp.dataset.rj, inp.value, "rng")));
    $$("[data-rk]").forEach((inp) => { if (rubricSum(bp.rubrics[inp.dataset.rk]) !== 100) inp.setAttribute("aria-invalid", "true"); });
    $$("[data-set]").forEach((inp) => (inp.onchange = () => { st[inp.dataset.set] = inp.checked; touch(); }));
    if ($("#arTeams")) $("#arTeams").oninput = (e) => { st.teams = Number(e.target.value); fieldErr(e.target, "arTeamsE", st.teams >= 2 && st.teams <= maxTeams ? "" : `Enter 2 to ${maxTeams} teams.`); touch(); };
    $("#arMax").oninput = (e) => {
      const raw = Number(e.target.value) || 0;
      st.max_players = Math.max(2, Math.min(m.max_players, raw || 2));
      fieldErr(e.target, "arMaxE", raw >= 2 && raw <= m.max_players ? "" : `Enter 2 to ${m.max_players} students.`);
      if (st.play_mode === "individual") st.teams = st.max_players; touch();
    };
    $("#arMode").onchange = (e) => {
      st.play_mode = e.target.value;
      if (st.play_mode === "individual") { st.teams = st.max_players; st.roles_rotation = false; st.multi_device = true; st.allow_custom_names = true; }
      else st.teams = Math.min(st.teams, 20);
      drawPlan(); touch();
    };
    $("#arThr").oninput = (e) => { st.quality_threshold = Number(e.target.value); touch(); };
    $("#arSpd").oninput = (e) => { st.speed_max = Number(e.target.value); touch(); };
    if ($("#arNames")) $("#arNames").oninput = (e) => { st.team_names = e.target.value.split("\n").map((x) => x.trim()).filter(Boolean); touch(); };
    $$("[data-preset]").forEach((b) => (b.onclick = async () => {
      if (H.dirty && !(await confirmDlg({ title: "Replace the rounds with this format?", body: "Unsaved edits to rounds will be lost.", confirmLabel: "Replace rounds" }))) return;
      H.s = await api(`/api/arena/sessions/${s.id}/apply-preset`, { method: "POST", json: { preset: b.dataset.preset } });
      H.bp = H.s.blueprint; H.dirty = false; H.refocus = `[data-preset="${b.dataset.preset}"]`; drawPlan();
    }));
    $("#arSave").onclick = (e) => savePlan(e.currentTarget);
    $("#arPreset").onclick = async () => {
      const v = await formDlg({ title: "Save as my preset", intro: "Rounds, timings, rubrics and settings are saved, not the case content.", fields: [{ id: "name", label: "Preset name", required: true, max: 60 }], ok: "Save preset" });
      if (!v) return;
      if (H.dirty && !(await savePlan())) return;
      await api("/api/arena/presets", { method: "POST", json: { name: v.name, session_id: s.id } }); toast("Preset saved. Choose it when you launch Case Arena from any case.");
    };
    $("#arOpen").onclick = async (e) => {
      const btn = e.currentTarget;
      if (localProblems().length) { renderReview(); say("Some settings need fixing before the lobby can open."); const c = $("#arReview .callout"); if (c) c.scrollIntoView({ block: "center" }); return; }
      if (H.dirty && !(await savePlan())) return;
      busy(btn, true, "Opening…");
      try { H.s = await api(`/api/arena/sessions/${s.id}/open`, { method: "POST" }); H.bp = H.s.blueprint; H.ann = null; drawHost(); }
      catch (err) { busy(btn, false); showProblems([err.message]); toast(err.message, true); }
    };
  }
  function showProblems(list) {
    const el = $("#arProblems"); if (!el) return;
    if (!list || !list.length) { el.className = ""; el.innerHTML = ""; return; }
    el.className = "callout warn";
    el.innerHTML = `${ico("alert-triangle")}<div><b>Before teams can join</b><ul>${list.map((p) => `<li>${esc(p)}</li>`).join("")}</ul></div>`;
  }
  async function savePlan(btn) {
    busy(btn, true, "Saving…");
    try {
      const r = await api(`/api/arena/sessions/${H.s.id}/blueprint`, { method: "PUT", json: { blueprint: H.bp, rev: H.s.rev } });
      H.s.rev = r.rev; H.bp = r.blueprint; H.s.blueprint = r.blueprint; H.s.problems = r.problems; H.dirty = false;
      busy(btn, false); $("#arSaved").textContent = `Saved at ${hm(Date.now() / 1000)}`; showProblems(r.problems); return true;
    } catch (e) { busy(btn, false); toast(e.message, true); if (/another window/.test(e.message)) { viewHost(H.s.id); } return false; }
  }

  /* ---- host console: round control | team status | join, timer, connection */
  async function act(action, extra = {}) {
    if (H.acting) return;
    H.acting = true;
    try { H.s = await api(`/api/arena/sessions/${H.s.id}/action`, { method: "POST", json: { action, ...extra } }); H.bp = H.s.blueprint; drawConsole(); }
    catch (e) { toast(e.message, true); }
    finally { H.acting = false; }
  }
  function screenUrl() { return `${location.origin}${location.pathname}#/arena/${H.s.id}/screen?k=${H.s.screen_key}`; }

  // Keyboard shortcuts work while the console is showing and focus is not in a field or dialog. One listener, removed on leaving.
  let keyOff = null;
  function bindKeys() {
    if (keyOff) return;
    const h = (e) => {
      if (e.ctrlKey || e.metaKey || e.altKey || H.acting || document.querySelector("dialog[open]")) return;
      const t = e.target; if (t && (/^(INPUT|TEXTAREA|SELECT)$/.test(t.tagName) || t.isContentEditable)) return;
      const click = (sel) => { const b = $(sel); if (b && !b.disabled) { e.preventDefault(); b.click(); } };
      const k = e.key.toLowerCase();
      if (k === "n") click("#arPrimary");
      else if (k === "p") click("[data-act=pause], [data-act=resume]");
      else if (k === "e" || k === "+") click("[data-act=extend]");
      else if (k === "l") click("[data-act=hide_board], [data-act=show_board]");
    };
    document.addEventListener("keydown", h);
    keyOff = () => { document.removeEventListener("keydown", h); keyOff = null; };
    window.addEventListener("hashchange", function off() { if (keyOff) keyOff(); window.removeEventListener("hashchange", off); });
  }

  function announceChange(s, rnd, bp) {
    const key = `${s.status}|${s.round_idx}|${s.round_state}`;
    if (H.ann === null) { H.ann = key; return; }
    if (H.ann === key) return;
    H.ann = key;
    const n = s.round_idx + 1;
    if (s.status === "ended") say("Game over. Final results are ready.");
    else if (s.status === "lobby") say("Lobby is open. Students can join.");
    else if (rnd && s.round_state === "open") say(`Round ${n} of ${bp.rounds.length} is open: ${rnd.title}.`);
    else if (rnd && s.round_state === "paused") say(`Round ${n} paused.`);
    else if (rnd && s.round_state === "locked") say(`Round ${n} is locked. Submissions are closed.`);
    else if (rnd && s.round_state === "revealed") say(`Round ${n} results are shown to the class.`);
  }

  function drawConsole() {
    const s = H.s, bp = s.blueprint, st = s.state || {}, rnd = bp.rounds[s.round_idx], m = meta;
    const next = bp.rounds[s.round_idx + 1], last = s.round_idx >= bp.rounds.length - 1;
    const open = s.round_state === "open", paused = s.round_state === "paused", locked = s.round_state === "locked", revealed = s.round_state === "revealed";
    const fk = focusKey(document.activeElement), wasOpen = openIds();
    announceChange(s, rnd, bp);
    const kbd = (k) => ` <kbd>${k}</kbd>`;
    const btn = (a, label, icon, extra = "") => `<button type="button" class="btn ghost small" data-act="${a}" ${extra}>${icon ? ico(icon) : ""}${label}</button>`;
    // one primary action for the current phase; everything else is secondary or lives under "More"
    let primary = null; const sec = [], more = [];
    if (s.status === "lobby") primary = { a: "start", label: "Start the game", icon: "play" };
    else if (s.status === "live") {
      if (!rnd) { if (next) primary = { a: "release", label: `Start round ${s.round_idx + 2}: ${esc(next.title)}`, icon: "play" }; }
      else if (open) { primary = { a: "lock", label: "Lock submissions", icon: "lock" }; sec.push(btn("pause", "Pause", "pause" , "") + kbdHint("P")); sec.push(btn("extend", "+1 min", "clock") + kbdHint("E")); }
      else if (paused) { primary = { a: "resume", label: "Resume the round", icon: "play" }; sec.push(btn("extend", "+1 min", "clock") + kbdHint("E")); sec.push(btn("lock", "Lock submissions", "lock")); }
      else if (locked) {
        const reply = rnd.mode === "challenge" && st.phase !== "reply";
        primary = reply ? { a: "open_reply", label: "Open right of reply", icon: "arrow-right" } : { a: "reveal", label: "Reveal results", icon: "eye" };
        if (reply) sec.push(btn("reveal", "Reveal results", "eye"));
        if (next) sec.push(btn("release", `Skip to round ${s.round_idx + 2}`, "arrow-right"));
      } else if (revealed) {
        primary = next ? { a: "release", label: `Start round ${s.round_idx + 2}: ${esc(next.title)}`, icon: "play" } : { a: "end", label: "Finish game and show final results", icon: "flag", confirm: true };
      }
      if (rnd && rnd.mode === "boardroom" && (locked || revealed)) more.push(st.vote2_open ? btn("close_vote2", "Close second vote", "") : btn("open_vote2", "Open second vote", ""));
      more.push(btn(s.leaderboard_hidden ? "show_board" : "hide_board", s.leaderboard_hidden ? "Show leaderboard to class" : "Hide leaderboard from class", s.leaderboard_hidden ? "eye" : "eye-off") + kbdHint("L"));
      if (bp.settings.audience_vote) more.push(st.audience && st.audience.open ? btn("audience_close", "Close audience vote", "") : `<button type="button" class="btn ghost small" id="arAud">${ico("users")}Audience vote</button>`);
    }
    function kbdHint(k) { return `<span class="sr-only"> (shortcut ${k})</span>`; }
    const tl = s.teams_detail || [];
    const counts = tl.reduce((o, t) => ((o[t.status] = (o[t.status] || 0) + 1), o), {});
    const stateLine = s.status === "ended" ? "Game over" : s.status === "lobby" ? "Lobby open: students are joining" : rnd ? `Round ${s.round_idx + 1} of ${bp.rounds.length}` : "Ready to start round 1";
    app.innerHTML = `
      <nav aria-label="Breadcrumb"><ol class="crumbs"><li><a href="#/arena">Case Arena</a></li><li><a href="#/case/${s.case_id}/arena">${esc(s.case_title)}</a></li><li aria-current="page">Host console</li></ol></nav>
      <header class="ar-head"><h1>${esc(s.title)}</h1>${badge(s.status)}</header>
      ${s.demo ? `<div class="callout warn">${ico("info")}<div>Demo mode: scores come from a simple rule-based heuristic, not AI. Review and override them as needed.</div></div>` : ""}
      <div class="ar-console">
        <section class="ar-zone ar-control card" aria-labelledby="arCtlH">
          <h2 id="arCtlH">Round control</h2>
          <p class="ar-stateline"><b>${stateLine}</b>${rnd ? ` ${rsChip(s.round_state)}${st.phase && st.phase !== "main" ? ` <span class="status neutral">${esc(st.phase)}</span>` : ""}` : ""}</p>
          ${rnd ? `<h3 class="ar-rtitle">${m.modes[rnd.mode].letter}. ${esc(rnd.title)}</h3><p class="small">${esc(rnd.instructions)}</p>${rnd.prep ? `<p class="muted small">Prep: ${esc(rnd.prep)}</p>` : ""}` : ""}
          ${primary ? `<button type="button" class="btn ar-primary block" id="arPrimary" data-act="${primary.a}" ${primary.confirm ? 'data-confirm="1"' : ""}>${ico(primary.icon)}${primary.label}${primary.a === "end" ? "" : " <kbd>N</kbd>"}</button>` : s.status === "ended" ? `<p class="muted">The game is over. Rankings and exports are below.</p>` : ""}
          ${sec.length ? `<div class="ar-sec cluster" role="group" aria-label="Round controls">${sec.join("")}</div>` : ""}
          ${more.length ? `<div class="ar-sec cluster" role="group" aria-label="Class display and votes">${more.join("")}</div>` : ""}
          ${s.status === "live" || s.status === "lobby" ? `<label class="check-row ar-calm"><input type="checkbox" id="arCalm" ${bp.settings.calm ? "checked" : ""}> Calm projector (no animation)</label>` : ""}
          <details id="arKeys"><summary>Keyboard shortcuts</summary><dl class="ar-keys"><dt><kbd>N</kbd></dt><dd>Primary action (next step)</dd><dt><kbd>P</kbd></dt><dd>Pause or resume</dd><dt><kbd>E</kbd> or <kbd>+</kbd></dt><dd>Add one minute</dd><dt><kbd>L</kbd></dt><dd>Show or hide the leaderboard</dd></dl><p class="muted small">Shortcuts are off while you type in a field or a dialog is open.</p></details>
          ${s.status === "live" && !(primary && primary.a === "end") ? `<div class="ar-danger"><p class="small muted">Ending the game shows final results to everyone and can't be undone.</p><button type="button" class="btn ghost danger small" data-act="end" data-confirm="1">${ico("stop")}End game</button></div>` : ""}
          <details id="arExports"><summary>Results and exports</summary><div class="stack" style="--gap:8px"><a class="btn ghost small" href="#/arena/${s.id}/rankings">${ico("trophy")}Rankings</a><a class="btn ghost small" href="/api/arena/sessions/${s.id}/export.csv">${ico("download")}Results CSV</a><a class="btn ghost small" href="/api/arena/sessions/${s.id}/export.csv?kind=audit">${ico("download")}Audit CSV</a></div></details>
        </section>

        <section class="ar-zone ar-teams" aria-labelledby="arTeamsH">
          <div class="ar-teams-head"><h2 id="arTeamsH">${bp.settings.play_mode === "individual" ? `Players (${tl.length}/${bp.settings.max_players})` : `Teams (${tl.length}/${bp.settings.teams})`}</h2>
            <p class="muted small ar-counts">${rnd && s.status === "live" ? `${counts.submitted || 0} submitted · ${counts.drafting || 0} drafting · ${(counts.not_started || 0) + (counts.waiting || 0)} not started` : `${tl.length} joined`}</p></div>
          ${tl.length ? `<ul class="ar-teamgrid" aria-label="Team status">${tl.map((t) => `<li class="ar-team ${t.disqualified ? "dq" : ""}" data-status="${t.status}">
            <div class="ar-team-top"><span class="who">${who(t.name, t.emblem, true)}</span>${t.disqualified ? `<span class="status failed">${ico("alert-triangle")}Paused</span>` : stChip(t.status)}</div>
            <div class="muted small">${plural(t.members.length, "member")}${t.members.length ? ": " + t.members.map((x) => esc(x.display_name || "?")).join(", ") : ""} · PIN <code>${t.pin}</code></div>
            ${t.submissions.length ? `<div class="muted small">${t.submissions.map((x) => `${x.kind === "reply" ? "Reply" : "Answer " + x.revision} at ${fmtTime(x.server_ts)}${x.complete ? "" : " (incomplete)"}`).join("<br>")}</div>` : ""}
            <div class="ar-score">${t.effective ? (t.effective.status === "ready" ? `<b class="tnum">${t.effective.quality}</b><span class="muted small">/100 · ${esc(t.effective.source)}${t.effective.approved ? " · approved" : ""}</span>` : `<span class="muted small">${t.effective.status === "pending" ? "<span class='spinner dark' aria-hidden='true'></span> Evaluating…" : "Scoring failed"}</span>`) : `<span class="muted small">No score yet</span>`}</div>
            <div class="ar-team-act">${t.submissions.length ? `<button type="button" class="btn ghost small" data-review="${t.id}">Review<span class="sr-only"> ${esc(t.name)}'s answer</span></button>` : ""}<button type="button" class="btn ghost small icon-only" data-more="${t.id}" aria-label="More actions for ${esc(t.name)}">${ico("more-horizontal")}</button></div></li>`).join("")}</ul>`
            : `<div class="card empty">${ico("users")}<p>No ${bp.settings.play_mode === "individual" ? "students" : "teams"} yet. Show the projector screen or share the code so students can join.</p></div>`}
          ${roundExtras(s, rnd)}
          ${(s.rebuttals || []).filter((r) => !r.decided).length ? `<div class="card"><h3>Rebuttal tokens</h3>${s.rebuttals.filter((r) => !r.decided).map((r) => `<div class="ar-item"><b>${esc(r.team_name)}</b> challenges <b>${esc(r.target_name)}</b>: “${esc(r.claim)}” <div class="muted small">Evidence: ${esc(r.evidence)}</div><div class="actions"><button class="btn small" data-reb="${r.id}" data-ok="1">Uphold (+2)</button><button class="btn ghost small" data-reb="${r.id}" data-ok="0">Not upheld</button></div></div>`).join("")}</div>` : ""}
          ${s.status === "ended" ? endPanel(s) : ""}
        </section>

        <aside class="ar-zone ar-side" aria-label="Join, timer and leaderboard">
          <div class="card ar-join">
            <div class="ar-timer" id="arTimer" role="timer" data-state="idle"></div>
            <div class="ar-conn-row"><span id="arConn" class="conn"></span></div>
            <p class="muted small">Join at</p><div class="ar-codebig" aria-label="Join code ${esc(s.code).split("").join(" ")}">${esc(s.code)}</div>
            <div class="small"><a href="${esc(localUrl(s.join_url))}" target="_blank" rel="noopener">${esc(localUrl(s.join_url))}</a></div>
            <img class="ar-qr" src="/api/arena/sessions/${s.id}/qr.svg" width="168" height="168" alt="QR code to join this game">
            <a class="btn ghost block" href="${esc(screenUrl())}" target="_blank" rel="noopener">${ico("monitor")}Open projector screen</a>
          </div>
          <div class="card"><h3>Leaderboard</h3><p class="muted small">Live, includes rounds not yet shown to the class.</p>${boardTable(s.leaderboard)}</div>
          <details id="arLog"><summary>Event log</summary><div class="ar-log">${(s.events || []).map((e) => `<div><span class="muted">${fmtTime(e.ts)}</span> ${esc(e.type.replace(/_/g, " "))}${e.payload && e.payload.team_id ? " · " + esc((tl.find((t) => t.id === e.payload.team_id) || {}).name || "") : ""}${e.payload && e.payload.title ? " · " + esc(e.payload.title) : ""}</div>`).join("")}</div></details>
        </aside>
      </div>`;
    reopen(wasOpen);
    $$("[data-act]").forEach((b) => (b.onclick = async () => {
      const a = b.dataset.act;
      if (b.dataset.confirm) {
        const ok = await confirmDlg({ title: "End the game?", body: "This ends the game for everyone and shows the final results. You can't undo it.", confirmLabel: "End game and show results", cancelLabel: "Keep playing", danger: true });
        if (!ok) return;
      }
      act(a, a === "extend" ? { seconds: 60 } : {});
    }));
    const aud = $("#arAud");
    if (aud) aud.onclick = async () => {
      const v = await formDlg({ title: "Audience vote", intro: "Students vote on their phones. Scores are not affected.", fields: [{ id: "cat", label: "Vote category", value: "Most persuasive pitch", required: true, max: 80 }], ok: "Open the vote" });
      if (v) act("audience_open", { category: v.cat });
    };
    const calm = $("#arCalm"); if (calm) calm.onchange = (e) => act("settings", { settings: { calm: e.target.checked } });
    $$("[data-review]").forEach((b) => (b.onclick = () => reviewDialog(b.dataset.review)));
    $$("[data-more]").forEach((b) => (b.onclick = () => teamDialog(b.dataset.more)));
    $$("[data-reb]").forEach((b) => (b.onclick = async () => { await api(`/api/arena/sessions/${s.id}/rebuttals/${b.dataset.reb}`, { method: "POST", json: { accept: b.dataset.ok === "1" } }); refreshHost(); }));
    const pr = $("#arPrintRes"); if (pr) pr.onclick = () => window.print();
    const rd = $("#arDebrief"); if (rd) rd.onclick = async () => { await api(`/api/arena/sessions/${s.id}/debrief`, { method: "POST" }); refreshHost(); };
    refocus(fk);
    bindKeys();
    const offset = s.timer.server_now - Date.now() / 1000;
    let shown = "";
    timerLoop(() => {
      const el = $("#arTimer"); if (!el) return;
      const rem = remainingOf(s.timer, offset);
      thresholds("host", `${s.round_idx}|${s.timer.deadline_at}`, rem);
      const c = clockState(rem, s.timer.state === "paused" ? "paused" : s.round_state);
      const html = clockHtml(c) || `<span class="tl">${s.status === "lobby" ? "Lobby open" : s.status === "ended" ? "Finished" : "No round running"}</span>`;
      if (html !== shown) { shown = html; el.innerHTML = html; el.dataset.state = c.k; }
    });
  }
  async function refreshHost() { H.s = await api(`/api/arena/sessions/${H.s.id}`); H.bp = H.s.blueprint; drawConsole(); }

  // A horizontal bar with its number written out: the text is the data, the bar is decoration.
  const barRow = (k, v, tot, cls) => `<div class="${cls}" role="listitem"><span class="bl">${esc(k)}</span><span class="bt" aria-hidden="true"><i style="width:${(v / tot) * 100}%"></i></span><b class="tnum">${v}${tot > 0 ? ` <span class="bp">(${Math.round((v / tot) * 100)}%)</span>` : ""}</b></div>`;
  const barList = (o, cls, label) => { const tot = Object.values(o).reduce((a, b) => a + b, 0) || 1; return `<div role="list" aria-label="${esc(label)}">${Object.entries(o).map(([k, v]) => barRow(k, v, tot, cls)).join("")}</div>`; };

  function roundExtras(s, rnd) {
    let h = "";
    if (s.distribution) h += `<div class="card"><h3>Decision vote</h3>${barList(s.distribution.first, "ar-bar", "Decision vote results")}${Object.keys(s.distribution.second).length ? `<h4>Second vote</h4>${barList(s.distribution.second, "ar-bar", "Second vote results")}` : ""}</div>`;
    if (s.simulation && Object.keys(s.simulation).length) {
      h += `<div class="card"><h3>Simulated consequences <span class="muted small">(instructor view)</span></h3><div class="table-wrap" tabindex="0" role="region" aria-label="Simulated consequences, scrolls sideways if it is wide"><table class="data"><caption class="sr-only">Simulated metrics by team</caption><thead><tr><th scope="col">Team</th>${Object.values(meta.metrics).map((x) => `<th scope="col" class="num">${esc(x)}</th>`).join("")}</tr></thead><tbody>${Object.entries(s.simulation).map(([tid, r]) => { const t = s.teams_detail.find((t) => t.id === tid) || {}; return `<tr><th scope="row"><span class="who">${who(t.name || "", t.emblem, false)}</span></th>${Object.keys(meta.metrics).map((k) => `<td class="num">${r.metrics[k]}</td>`).join("")}</tr>`; }).join("")}</tbody></table></div></div>`;
    }
    if (s.audience_results && s.audience_results.category) h += `<div class="card"><h3>Audience vote: ${esc(s.audience_results.category)} <span class="status ${s.audience_results.open ? "running" : "neutral"}">${s.audience_results.open ? "Open" : "Closed"}</span></h3>${(s.audience_results.votes || []).map((v) => `<div>${esc(v.team)}: <b>${v.votes}</b></div>`).join("") || "<p class='muted small'>No votes yet.</p>"}</div>`;
    return h;
  }

  function endPanel(s) {
    const d = (s.state || {}).debrief || {};
    const list = (t, arr) => (arr && arr.length ? `<h4>${t}</h4><ul>${arr.map((x) => `<li>${esc(x)}</li>`).join("")}</ul>` : "");
    return `<div class="card"><h3>Awards</h3><ul class="ar-awards">${(s.awards || []).map((a) => `<li>${ico(a.kind === "achievement" ? "star" : "trophy")}<div><b>${esc(a.title)}</b>: ${esc(a.team)}<div class="muted small">${esc(a.why)}</div></div></li>`).join("")}</ul></div>
      <div class="card"><h3>Instructor debrief</h3>${d.status === "running" ? `<p role="status"><span class="spinner dark" aria-hidden="true"></span> Writing the debrief…</p>` : d.status === "failed" ? `<p>${esc(d.error || "Failed.")}</p>` : `
        <p>${esc(d.summary || "")}</p>${list("Common misconceptions", d.misconceptions)}${list("Strong arguments", d.strong_arguments)}${list("Unsupported assumptions", d.unsupported_assumptions)}${list("Stakeholders overlooked", d.overlooked_stakeholders)}${list("Concepts worth revisiting", d.concepts_to_revisit)}
        ${(d.decision_changes || []).length ? `<h4>Decision changes between votes</h4><ul>${d.decision_changes.map((c) => `<li>${esc(c.team)}: ${esc(c.first || "–")} to ${esc(c.second)}${c.changed ? " <b>(changed)</b>" : ""}</li>`).join("")}</ul>` : ""}
        <h4>Student reflection prompt</h4><p class="quote">${esc(d.reflection_prompt || "")}</p><p class="muted small">${esc(d.disclaimer || "")}</p>`}
        <div class="actions"><button class="btn ghost small" id="arDebrief">${ico("refresh")}Regenerate debrief</button><button class="btn ghost small" id="arPrintRes">${ico("printer")}Print results</button></div></div>`;
  }

  // Show a submitted answer with readable labels; skip empty fields.
  function fieldList(obj) {
    const label = (k) => k.replace(/_/g, " ").replace(/^./, (c) => c.toUpperCase());
    const show = (v) => (v && typeof v === "object" ? Object.entries(v).map(([a, b]) => `${label(a)} ${b}`).join(", ") : String(v));
    const rows = Object.entries(obj || {}).filter(([, v]) => v !== "" && v != null && !(typeof v === "object" && !Object.keys(v).length));
    return rows.length ? rows.map(([k, v]) => `<div class="small"><b>${esc(label(k))}</b>: ${esc(show(v))}</div>`).join("") : `<p class="muted small">Nothing recorded.</p>`;
  }

  // Leaderboard as a real table: rank is written, a move is an arrow plus words.
  function boardTable(b) {
    if (!b || !b.rows || !b.rows.length) return `<p class="muted small">No scores yet.</p>`;
    return `<div class="table-wrap" tabindex="0" role="region" aria-label="Leaderboard, scrolls sideways if it is wide"><table class="data ar-board"><caption class="sr-only">Leaderboard</caption><thead><tr><th scope="col" class="num">Rank</th><th scope="col">Team</th><th scope="col" class="num">Total</th></tr></thead><tbody>
      ${b.rows.map((r) => `<tr class="${r.disqualified ? "dq" : ""}"><td class="num">${r.rank}${r.movement ? `<div>${mv(r.movement)}</div>` : ""}</td>
        <td><span class="who">${who(r.name, r.emblem, false)}</span><div class="muted small">Quality ${r.quality} · Speed ${r.speed} · Bonus ${r.bonus}</div></td><td class="num"><b>${r.total}</b></td></tr>`).join("")}</tbody></table></div>`;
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
    openDlg(`<h2>${esc(t.name)}: ${esc(rnd.title)}</h2>
      ${t.submissions.map((x) => `<details ${x === sub ? "open" : ""}><summary>${x.kind === "reply" ? "Reply" : "Revision " + x.revision} · ${fmtTime(x.server_ts)} (server time)${x.complete ? "" : " · incomplete"}${x.hidden ? " · hidden" : ""}</summary>${content(x.content)}
        <div class="actions"><button class="btn ghost small" data-hide="${x.id}" data-on="${x.hidden ? 0 : 1}">${x.hidden ? "Unhide" : "Hide (inappropriate)"}</button><button class="btn ghost small" data-exc="${x.id}" data-on="${x.excerpt_approved ? 0 : 1}">${x.excerpt_approved ? "Withdraw excerpt" : "Allow excerpt on projector"}</button></div></details>`).join("")}
      ${eff ? `<h3>Score: ${eff.quality}/100 <span class="muted small">(${esc(eff.source)}${eff.source === "ai" && s.demo ? ", demo heuristic" : ""} · rubric v${eff.rubric_version || 1} · confidence ${esc(eff.confidence || "")})</span></h3>
        ${(eff.flags || []).length ? `<div class="callout warn">${ico("alert-triangle")}<div>${eff.flags.map(esc).join("<br>")}</div></div>` : ""}
        <div class="table-wrap" tabindex="0" role="region" aria-label="Score by criterion, scrolls sideways if it is wide"><table class="data"><caption class="sr-only">Score by criterion, with override</caption><tr><th scope="col">Criterion</th><th scope="col">Score</th><th scope="col">Why</th><th scope="col">Override</th></tr>${eff.criteria.map((c) => `<tr><td>${esc(c.label)}</td><td>${c.score}/${c.points}</td><td>${esc(c.rationale || "")} ${(c.evidence || []).map((e) => `<span class="chip">${esc(e)}</span>`).join("")}</td><td><input type="number" step="0.5" min="0" max="${c.points}" data-ov="${c.key}" value="${c.score}" style="width:90px" aria-label="Override for ${esc(c.label)}"></td></tr>`).join("")}</table></div>
        ${rv.strengths ? `<p class="small"><b>Strengths:</b> ${rv.strengths.map(esc).join("; ")}</p><p class="small"><b>Gaps:</b> ${(rv.gaps || []).map(esc).join("; ")}</p><p class="small"><b>One improvement:</b> ${esc(rv.improvement || "")}</p>` : ""}
        ${(rv.claims || []).length ? `<p class="small"><b>Claims:</b> ${rv.claims.map((c) => `<span class="claim claim-${c.type}">${esc(c.type)}</span> ${esc(c.text)}`).join(" · ")}</p>` : ""}
        ${rv.defensible_alternatives ? `<p class="small muted">Also defensible: ${esc(rv.defensible_alternatives)}</p>` : ""}
        ${ai && ai !== eff ? `<p class="muted small">AI score kept for audit: ${ai.quality}/100</p>` : ""}
        <div class="field"><label for="ovC">Comment (shown to the team)</label><input type="text" id="ovC" value="${esc(eff.comment || "")}"></div>
        <div class="actions">${eff.source !== "instructor" ? `<button class="btn small" id="ovApprove">${ico("check")}Approve score</button>` : ""}<button class="btn ghost small" id="ovSave">Save override</button><button class="btn ghost small" id="ovRe">${ico("refresh")}Re-evaluate</button><button class="btn ghost small" data-close>Close</button></div>`
        : `<p class="muted" role="status">${scores.some((x) => x.status === "pending") ? "Evaluating…" : "No score yet."}</p><div class="actions"><button class="btn ghost small" id="ovRe">${ico("refresh")}Evaluate</button><button class="btn ghost small" data-close>Close</button></div>`}`, true);
    const done = async () => { closeDlg(); await refreshHost(); };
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
    openDlg(`<h2>${esc(t.name)}</h2>
      <p class="muted small">Team PIN <code>${t.pin}</code> (for extra devices or reconnecting). ${t.mission ? `Secret mission: <i>${esc(t.mission.text)}</i>.` : ""} ${pu.length ? `Power-ups used: ${pu.map(esc).join(", ")}.` : ""}</p>
      <h3>Bonus or penalty</h3>
      <div class="row"><div class="field"><label for="bnP">Points</label><input type="number" id="bnP" min="-10" max="10" step="0.5" value="2"></div>
        <div class="field"><label for="bnC">Type</label><select id="bnC"><option value="discretionary">Instructor bonus</option><option value="comeback">Comeback challenge (lower half only, max ${s.blueprint.settings.comeback_max})</option><option value="mission">Secret mission accomplished</option><option value="penalty">Penalty</option></select></div></div>
      <div class="field"><label for="bnR">Reason (recorded in the audit trail)</label><input type="text" id="bnR"></div>
      <div class="actions"><button class="btn small" id="bnGo">Award</button>
        <button class="btn ghost small" id="tmRev">Request a revision</button>
        <button class="btn ghost small" id="tmSpot">60-second spotlight</button>
        <button class="btn ghost small ${t.disqualified ? "" : "danger"}" id="tmDq">${t.disqualified ? "Reinstate team" : "Pause or disqualify team"}</button>
        <button class="btn ghost small" data-close>Close</button></div>`);
    $("#bnGo").onclick = async () => {
      const p = Number($("#bnP").value), cat = $("#bnC").value;
      try { await api(`/api/arena/sessions/${s.id}/bonus`, { method: "POST", json: { team_id: t.id, points: cat === "penalty" ? -Math.abs(p) : p, reason: $("#bnR").value, category: cat } }); closeDlg(); refreshHost(); }
      catch (e) { toast(e.message, true); }
    };
    $("#tmRev").onclick = () => { closeDlg(); act("request_revision", { team_id: t.id }); };
    $("#tmSpot").onclick = () => { closeDlg(); act("spotlight", { team_id: t.id, seconds: 60 }); };
    $("#tmDq").onclick = async () => {
      if (!t.disqualified && !(await confirmDlg({ title: "Pause this team?", body: "Their answers stop counting and they can't submit.", confirmLabel: "Pause team", danger: true }))) return;
      closeDlg(); act("disqualify_team", { team_id: t.id, on: !t.disqualified });
    };
  }

  /* ---------------------------------------------------------------- projector (stage theme: always dark, 32 px minimum) */
  const P = { prev: null }, STAGE = { on: false, theme: null };
  function stageOn() {
    const root = document.documentElement;
    if (!STAGE.on) { STAGE.on = true; STAGE.theme = root.getAttribute("data-theme"); }
    root.setAttribute("data-theme", "dark");
    document.body.classList.add("arena-screen");
  }
  function stageOff() {
    if (!STAGE.on) return;
    STAGE.on = false;
    const root = document.documentElement;
    if (STAGE.theme === null) root.removeAttribute("data-theme"); else root.setAttribute("data-theme", STAGE.theme);
    document.body.classList.remove("arena-screen");
  }
  async function viewScreen(sid, key) {
    stageOn();
    window.addEventListener("hashchange", function off() { stageOff(); window.removeEventListener("hashchange", off); });
    P.prev = null;
    const load = async () => { const d = await papi(`/api/arena/screen/${sid}?k=${encodeURIComponent(key)}`); drawScreen(d, sid, key); };
    try { await load(); } catch (e) { app.innerHTML = `<div class="ar-screen"><h1 class="sc-err">${esc(e.message)}</h1></div>`; return; }
    startLive(sid, `?k=${encodeURIComponent(key)}`, load, "#scConn", 0, 0, true);
  }
  function drawScreen(d, sid, key) {
    const calm = d.calm, r = d.round, b = d.leaderboard;
    const rankChange = P.prev && P.prev.rev !== d.rev;
    P.prev = d;
    // big classes (25+ players): a running count instead of name tiles, because names would drop below 32 px
    const many = d.teams.length > 24;
    const subCount = d.teams.filter((x) => x.status === "submitted").length;
    const countLine = (inRound) => many ? `<div class="sc-count">${inRound ? `<b class="tnum">${subCount}</b> of <b class="tnum">${d.teams.length}</b> submitted<div class="sc-meter" aria-hidden="true"><i style="width:${d.teams.length ? (subCount / d.teams.length) * 100 : 0}%"></i></div>` : `<b class="tnum">${d.teams.length}</b> joined`}</div>` : "";
    const tiles = many ? "" : d.teams.map((t) => `<li class="sc-tile sc-${t.status} ${t.disqualified ? "dq" : ""}"><span class="sc-who">${who(t.name, t.emblem, true)}</span>${stChip(t.status)}</li>`).join("");
    const joinUrl = esc(localUrl(d.join_url));
    const qr = `/api/arena/screen/${sid}/qr.svg?k=${encodeURIComponent(key)}`;
    let main = "";
    const lobby = d.status === "lobby" || (d.status === "live" && d.round_idx < 0);
    if (lobby) {
      main = `<div class="sc-join"><div><div class="sc-label">Join the arena</div><div class="sc-code" aria-label="Join code ${esc(d.code).split("").join(" ")}">${esc(d.code)}</div><div class="sc-url">${joinUrl}</div></div>
        <img class="sc-qr big" src="${qr}" width="360" height="360" alt="QR code to join"></div>
        ${countLine(false)}
        ${many ? "" : `<ul class="sc-tiles">${tiles || `<li class="sc-empty">Waiting for players…</li>`}</ul>`}`;
    } else if (d.status === "ended") {
      const top = (b && b.rows || []).filter((x) => !x.disqualified).slice(0, 3);
      main = `<ol class="sc-podium ${calm ? "" : "anim"}" aria-label="Final top three">${[1, 0, 2].map((i) => top[i] ? `<li class="pod p${i + 1}"><div class="pod-name">${who(top[i].name, top[i].emblem, true)}</div><div class="pod-bar"><b>${ordinal(i + 1)}</b><span class="tnum">${top[i].total} pts</span></div></li>` : "").join("")}</ol>
        <ul class="sc-awards">${(d.awards || []).slice(0, 6).map((a) => `<li class="sc-award">${ico(a.kind === "achievement" ? "star" : "trophy")}<div><b>${esc(a.title)}</b> <span>${esc(a.team)}</span></div></li>`).join("")}</ul>
        <p class="sc-reflect">${esc(d.reflection_prompt || "")}</p>`;
    } else {
      main = `${r && r.twist && d.timer.state === "open" ? `<div class="sc-twist ${calm ? "" : "anim"}"><div class="sc-label">${ico("alert-triangle")}Plot twist</div><h2>${esc(r.twist.title)}</h2><p>${esc(r.twist.description)}</p></div>` : ""}
        ${r ? `<div class="sc-round"><div class="sc-label">Round ${d.round_idx + 1} of ${d.rounds}${d.phase === "reply" ? " · Right of reply" : ""}</div><h2>${esc(r.title)}</h2><p>${esc(r.instructions)}</p></div>` : ""}
        ${d.distribution ? distBars(d.distribution) : ""}
        ${d.simulation ? simTable(d.simulation, d.metric_labels) : ""}
        ${countLine(true)}
        ${many ? "" : `<ul class="sc-tiles">${tiles}</ul>`}
        ${r && (d.timer.state === "open" || d.timer.state === "paused") ? `<ul class="sc-rubric" aria-label="How answers are scored">${r.rubric.map((c) => `<li>${esc(c.label)} <b class="tnum">${c.points}</b></li>`).join("")}${r.speed_bonus ? `<li>Speed bonus <b>+5</b></li>` : ""}</ul>` : ""}`;
    }
    const joinCard = lobby ? "" : `<div class="sc-card sc-joinmini"><div class="sc-label">Join at</div><div class="sc-url">${joinUrl}</div><div class="sc-minirow"><div class="sc-code sm" aria-label="Join code ${esc(d.code).split("").join(" ")}">${esc(d.code)}</div><img class="sc-qr" src="${qr}" width="200" height="200" alt="QR code to join"></div></div>`;
    const rows = b ? (b.rows || []).filter((x) => !x.disqualified).slice(0, 8) : [];
    const side = `${joinCard}${b && (b.rows || []).length ? `<div class="sc-card sc-board"><div class="sc-label">Leaderboard</div><table class="sc-table"><caption class="sr-only">Leaderboard</caption><thead class="sr-only"><tr><th scope="col">Rank</th><th scope="col">Team</th><th scope="col">Total</th></tr></thead><tbody>${rows.map((x) => `<tr class="${rankChange && !calm && x.movement ? "moved" : ""}"><td class="rk tnum">${x.rank}</td><td class="nm"><span class="sc-who">${who(x.name, x.emblem, false)}</span>${x.movement ? mv(x.movement) : ""}</td><td class="tt tnum">${x.total}</td></tr>`).join("")}</tbody></table>${highlights(d)}</div>` : b ? "" : `<div class="sc-card sc-board hidden-board"><div class="sc-label">Leaderboard</div><p>Hidden until the reveal.</p></div>`}
      ${d.audience ? `<div class="sc-card sc-aud"><div class="sc-label">Audience vote: ${esc(d.audience.category || "")}${d.audience.open ? " (open now)" : ""}</div>${(d.audience.votes || []).map((v) => `<div>${esc(v.team)} <b class="tnum">${v.votes}</b></div>`).join("")}</div>` : ""}
      ${(d.feed || []).length ? `<div class="sc-card sc-feed"><div class="sc-label">Activity</div><ul>${(d.feed || []).slice(0, 3).map((f) => `<li><b>${esc(f.team)}</b> ${esc(f.text || "")}${f.excerpt ? `<div class="ex">“${esc(f.excerpt)}”</div>` : ""}</li>`).join("")}</ul></div>` : ""}`;
    app.innerHTML = `<div class="ar-screen ${calm ? "calm" : ""}">
      <header class="sc-head"><div class="sc-heading"><h1 class="sc-title">${esc(d.title)}</h1><div class="sc-sub">${esc(d.case_title)}</div></div><div class="sc-clockwrap"><div class="sc-clock" id="scClock" role="timer" data-state="idle"></div><div id="scConn" class="conn"></div></div></header>
      <div class="sc-body"><div id="scMain" tabindex="-1">${main}</div><aside aria-label="Leaderboard and how to join">${side}</aside></div>
      ${d.spotlight ? `<div class="sc-spot" role="dialog" aria-label="60-second pitch"><div class="sc-label">60-second pitch</div><h2>${who(d.spotlight.team, d.spotlight.emblem, true)}</h2><div class="sc-spotclock tnum" id="scSpot"></div></div>` : ""}
    </div>`;
    const offset = d.timer.server_now - Date.now() / 1000;
    let shown = "";
    timerLoop(() => {
      const el = $("#scClock"); if (!el) return;
      const rem = remainingOf(d.timer, offset);
      const c = clockState(rem, d.timer.state);
      const html = clockHtml(c);
      if (html !== shown) { shown = html; el.innerHTML = html; el.dataset.state = c.k; }
      const sp = $("#scSpot"); if (sp && d.spotlight) { const x = d.spotlight.until - (Date.now() / 1000 + offset); sp.textContent = x > 0 ? mmss(x) : "Time!"; }
    });
  }
  function distBars(dist) {
    return `<div class="sc-card sc-dist"><div class="sc-label">Boardroom decisions</div>${barList(dist.first, "sc-bar", "Boardroom decisions")}${Object.keys(dist.second || {}).length ? `<div class="sc-label">After reconsidering</div>${barList(dist.second, "sc-bar", "Decisions after reconsidering")}` : ""}</div>`;
  }
  function simTable(rows, labels) {
    return `<div class="sc-card sc-sim"><div class="sc-label">Simulated consequences · not historical data</div><table class="sc-table"><caption class="sr-only">Simulated consequences by team</caption><thead><tr><th scope="col">Team</th>${Object.values(labels).map((l) => `<th scope="col">${esc(l)}</th>`).join("")}</tr></thead><tbody>${rows.map((r) => `<tr><th scope="row"><span class="sc-who">${who(r.team, r.emblem, false)}</span></th>${Object.keys(labels).map((k) => `<td class="tnum ${r.metrics[k] >= 100 ? "pos" : "neg"}">${r.metrics[k]} <span class="sr-only">${r.metrics[k] >= 100 ? "above" : "below"} baseline</span></td>`).join("")}</tr>`).join("")}</tbody></table></div>`;
  }
  function highlights(d) {
    const b = d.leaderboard; if (!b) return "";
    const last = (b.counted_rounds || []).slice(-1)[0];
    const h = last !== undefined ? b.highlights[last] || b.highlights[String(last)] : null;
    if (!h) return "";
    const name = (id) => { const t = d.teams.find((x) => x.id === id); return t ? who(t.name, t.emblem, false) : ""; };
    const lab = { first_submission: "First submission", fastest_valid: "Fastest valid answer", quality_leader: "Quality leader", best_evidence: "Strongest evidence", most_feasible: "Most feasible plan", best_challenge: "Best challenge" };
    const items = Object.entries(lab).filter(([k]) => h[k]).slice(0, 2);
    return items.length ? `<ul class="sc-hl">${items.map(([k, l]) => `<li><span class="sc-label">${l}</span> <span class="sc-who">${name(h[k])}</span></li>`).join("")}</ul>` : "";
  }

  /* ---------------------------------------------------------------- team screen (phone) */
  const T = { code: null, token: null, d: null, formKey: null, saveT: null, pendingKey: null, tab: "brief", tabKey: null, bar: null, barSig: "" };
  const tokKey = (code) => `arena:${code}`;
  const playOff = () => { document.body.classList.remove("arena-play"); };

  async function viewPlay(code) {
    document.body.classList.add("arena-play");
    window.addEventListener("hashchange", function off() { playOff(); window.removeEventListener("hashchange", off); });
    code = (code || "").toUpperCase();
    T.code = code; T.token = code ? localStorage.getItem(tokKey(code)) : null; T.formKey = null; T.tabKey = null; T.barSig = "";
    if (!code) return drawCodeEntry();
    if (T.token) {
      try { await loadPlay(); return; } catch (e) { if (e.status !== 401) { app.innerHTML = `<div class="card ar-play"><h2>${esc(e.message)}</h2><a class="btn block" href="#/play">Try another code</a></div>`; return; } localStorage.removeItem(tokKey(code)); T.token = null; }
    }
    drawJoin();
  }
  const fieldMsg = (id, msg) => { const e = $("#" + id); if (e) e.innerHTML = msg ? ico("alert-triangle") + esc(msg) : ""; };
  function drawCodeEntry() {
    app.innerHTML = `<div class="card ar-play ar-joincard"><span class="arena-kicker">${ico("trophy")}Case Arena</span><h1>Join your class game</h1>
      <div class="field"><label for="jcCode">Session code</label><input type="text" id="jcCode" class="ar-codein" autocomplete="off" autocapitalize="characters" spellcheck="false" maxlength="6" aria-describedby="jcErr"><div class="field-error" id="jcErr"></div></div>
      <button class="btn block" id="jcGo">Continue</button></div>`;
    $("#jcGo").onclick = () => { const c = $("#jcCode").value.trim().toUpperCase(); if (!c) { fieldMsg("jcErr", "Type the code shown on the screen."); $("#jcCode").setAttribute("aria-invalid", "true"); $("#jcCode").focus(); return; } location.hash = `#/play/${c}`; };
    $("#jcCode").onkeydown = (e) => { if (e.key === "Enter") $("#jcGo").click(); };
  }
  async function drawJoin() {
    let L;
    try { L = await papi(`/api/arena/lookup/${T.code}`); } catch (e) { app.innerHTML = `<div class="card ar-play"><h2>${esc(e.message)}</h2><a class="btn block" href="#/play">Enter another code</a></div>`; return; }
    if (L.play_mode === "individual") return drawJoinSolo(L);
    app.innerHTML = `<div class="card ar-play ar-joincard"><span class="arena-kicker">${ico("trophy")}Case Arena · ${esc(L.case_title)}</span><h1>${esc(L.title)}</h1>
      ${L.full ? `<div class="callout warn">${ico("info")}<div>All team places are taken. Join an existing team with its PIN.</div></div>` : `
      <h2 class="h-sm">Start a new team</h2>
      <div class="chips" role="group" aria-label="Team names">${L.available_names.map((n) => `<button type="button" class="chip" data-name="${esc(n)}" aria-pressed="false">${glyph(n)}${esc(n)}</button>`).join("")}</div>
      ${L.allow_custom_names ? `<div class="field" style="margin-top:12px"><label for="jnName">…or your own team name</label><input type="text" id="jnName" maxlength="40" autocomplete="off"></div>` : `<input type="hidden" id="jnName">`}`}
      ${L.multi_device && L.teams.length ? `<h2 class="h-sm">Join a team that already exists</h2><div class="row"><div class="field"><label for="jnTeam">Team</label><select id="jnTeam"><option value="">Choose…</option>${L.teams.map((t) => `<option>${esc(t.name)}</option>`).join("")}</select></div><div class="field"><label for="jnPin">Team PIN</label><input type="text" id="jnPin" inputmode="numeric" maxlength="4" autocomplete="off"></div></div>` : ""}
      <div class="field"><label for="jnMember">Your first name <span class="hint">(optional, only your team and instructor see it)</span></label><input type="text" id="jnMember" maxlength="40" autocomplete="given-name"></div>
      <div class="field-error" id="jnErr" role="alert"></div>
      <button class="btn block" id="jnGo">Join the arena</button><p class="muted small">${esc(L.privacy)}</p></div>`;
    let picked = "";
    $$("[data-name]").forEach((b) => (b.onclick = () => { picked = b.dataset.name; $$("[data-name]").forEach((x) => x.setAttribute("aria-pressed", String(x === b))); if ($("#jnName")) $("#jnName").value = ""; }));
    $("#jnGo").onclick = async (e) => {
      const btn = e.currentTarget;
      const existing = $("#jnTeam") && $("#jnTeam").value;
      const name = existing || ($("#jnName") && $("#jnName").value.trim()) || picked;
      if (!name) { fieldMsg("jnErr", "Choose a team name, or type your own."); return; }
      fieldMsg("jnErr", "");
      busy(btn, true, "Joining…");
      try {
        const r = await papi("/api/arena/join", { method: "POST", json: { code: T.code, team_name: name, member_name: $("#jnMember").value, pin: existing ? $("#jnPin").value : "" } });
        localStorage.setItem(tokKey(T.code), r.token); T.token = r.token;
        if (r.created) toast(`Team created. Your team PIN is ${r.pin}: share it with teammates joining on other devices.`);
        await loadPlay();
      } catch (err) { busy(btn, false); fieldMsg("jnErr", err.message); }
    };
  }
  // Individual play: each student registers with their own name on their own phone.
  function drawJoinSolo(L) {
    app.innerHTML = `<div class="card ar-play ar-joincard"><span class="arena-kicker">${ico("trophy")}Case Arena · ${esc(L.case_title)}</span><h1>${esc(L.title)}</h1>
      ${L.full ? `<div class="callout warn">${ico("info")}<div>This game is full (${L.max_players} students). If you already joined on another device, enter your name and PIN below.</div></div>` : `<p class="muted">${L.players} of ${L.max_players} students have joined.</p>`}
      <div class="field"><label for="jnMember">Your name</label><input type="text" id="jnMember" maxlength="40" autocomplete="name" placeholder="e.g. Priya S." aria-describedby="jnErr"><div class="field-error" id="jnErr" role="alert"></div></div>
      <details ${L.full ? "open" : ""}><summary>Joining again on another device?</summary>
        <div class="field"><label for="jnPin">Your 4-digit PIN <span class="hint">(shown at the top of your first screen)</span></label><input type="text" id="jnPin" inputmode="numeric" maxlength="4" autocomplete="off"></div></details>
      <button class="btn block" id="jnGo">Join the game</button>
      <p class="muted small">Your name is shown to your instructor and, on the leaderboard, to the class. It is kept for this game only.</p></div>`;
    $("#jnMember").focus();
    const go = async () => {
      const name = $("#jnMember").value.trim();
      if (!name) { fieldMsg("jnErr", "Type your name."); $("#jnMember").setAttribute("aria-invalid", "true"); $("#jnMember").focus(); return; }
      fieldMsg("jnErr", "");
      busy($("#jnGo"), true, "Joining…");
      try {
        const r = await papi("/api/arena/join", { method: "POST", json: { code: T.code, team_name: name, member_name: name, pin: $("#jnPin").value.trim() } });
        localStorage.setItem(tokKey(T.code), r.token); T.token = r.token;
        if (r.created) toast(`You're in! Your PIN is ${r.pin}: you'll need it only to continue on another device.`);
        await loadPlay();
      } catch (err) { busy($("#jnGo"), false); fieldMsg("jnErr", err.message); }
    };
    $("#jnGo").onclick = go;
    $("#jnMember").onkeydown = (e) => { if (e.key === "Enter") go(); };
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
    if (!live || live.sid !== d.session.id) {
      const L = startLive(d.session.id, `?t=${encodeURIComponent(T.token)}`, async () => { const rev = await refreshPlay(); retryPending(); return rev; }, "#plConn", 600, 1500, true);
      L.onState = offlineBanner;
    }
    retryPending();
  }
  // Offline/reconnect banner: shown when the browser is offline or the live link is down.
  function offlineBanner() {
    const el = $("#plOffline"); if (!el) return;
    const down = !navigator.onLine || (live && !live.alive && live.everAlive);
    el.hidden = !down;
    if (down) el.innerHTML = `${ico("alert-triangle")}<div><b>${navigator.onLine ? "Reconnecting…" : "You're offline."}</b> Your answer is saved on this device and will be sent when you're back.</div>`;
  }
  window.addEventListener("online", () => { offlineBanner(); retryPending(); });
  window.addEventListener("offline", offlineBanner);

  const playTabs = () => {
    const d = T.d, round = d.round && d.session.status === "live" && d.round_idx >= 0;
    const alerts = (d.vote2 ? 1 : 0) + (d.audience ? 1 : 0);
    return [["brief", round ? "Brief" : "Game"], ...(round ? [["answer", "Answer"]] : []), ["more", alerts ? "Scores and votes" : "Scores and more", alerts]];
  };
  function showTab(tab, focus) {
    T.tab = tab;
    $("#plRound").hidden = tab !== "brief"; $("#plForm").hidden = tab !== "answer"; $("#plSide").hidden = tab !== "more";
    $$("#plTabs [data-tab]").forEach((b) => b.setAttribute("aria-pressed", String(b.dataset.tab === tab)));
    drawBar();
    if (focus) window.scrollTo({ top: 0 });
  }

  function drawPlay() {
    const d = T.d;
    if (!$("#plShell")) {
      app.innerHTML = `<div class="ar-play" id="plShell"><div class="pl-offline callout warn" id="plOffline" role="status" hidden></div><header class="pl-head" id="plHead"></header><div id="plTimer" class="pl-timer" role="timer" data-state="idle"></div><div class="segmented pl-tabs" id="plTabs" role="group" aria-label="Screens"></div><div id="plRound"></div><div id="plForm"></div><div id="plSide"></div><div class="sr-only" id="plSaved" role="status" aria-live="polite"></div><div class="pl-bar" id="plBar" hidden><span class="pl-saved" id="plSavedVis" aria-hidden="true"></span><div id="plAction"></div></div></div>`;
      $("#plTabs").addEventListener("click", (e) => { const b = e.target.closest("[data-tab]"); if (b) showTab(b.dataset.tab, true); });
    }
    const t = d.team;
    $("#plHead").innerHTML = `<span class="who">${who(t.name, t.emblem, true)}</span><div class="pl-meta muted small">PIN ${t.pin} · ${esc(d.session.case_title)}</div><span id="plConn" class="conn"></span>`;
    if (live && live.mark) live.mark(); // the header was redrawn: write the connection state again
    // round information (safe to redraw). Disclosures keep their open state across redraws.
    const wasOpen = $$("#plRound details").map((x) => x.open);
    const r = d.round;
    let roundHtml = "";
    const inRound = d.session.status === "live" && d.round_idx >= 0 && r;
    if (d.session.status === "lobby" || (d.session.status === "live" && d.round_idx < 0)) {
      roundHtml = `<div class="card"><h2>You're in</h2><p>Wait for your instructor to start the first round. Keep this page open: it updates by itself.</p>${identityPicker(t)}</div>`;
    } else if (d.session.status === "ended") {
      roundHtml = `<div class="card"><h2>The game is over</h2><p>Open <b>Scores and more</b> to see your results and the final awards.</p></div>`;
    } else if (r) {
      roundHtml = `<div class="card pl-round"><div class="muted small">Round ${d.round_idx + 1} of ${d.session.rounds} · ${esc(r.letter)}. ${esc(r.mode_name)}${d.phase === "reply" ? " · Right of reply" : ""}</div><h2>${esc(r.title)}</h2><p>${esc(r.instructions)}</p>
        ${r.twist ? `<div class="callout warn">${ico("alert-triangle")}<div><b>Plot twist: ${esc(r.twist.title)}</b><p>${esc(r.twist.description)}</p></div></div>` : ""}
        ${d.wildcard ? `<div class="callout">${ico("sparkles")}<div><b>Wildcard</b><p>${esc(d.wildcard)}</p></div></div>` : ""}
        ${d.clue ? `<div class="callout">${ico("lightbulb")}<div><b>Clue:</b> ${esc(d.clue)}</div></div>` : ""}
        ${d.revision_requested ? `<div class="callout warn">${ico("info")}<div>Your instructor has asked for a revision. You may submit again.</div></div>` : ""}
        <details><summary>How you'll be scored</summary><ul class="small">${r.rubric.map((c) => `<li>${esc(c.label)}: <b>${c.points}</b></li>`).join("")}</ul>${r.speed_bonus ? `<p class="small">Speed bonus up to 5 points, only for complete answers that meet the quality threshold.</p>` : ""}</details>
        ${(d.evidence || []).length ? `<details><summary>Case evidence for this round</summary>${d.evidence.map((e) => `<div class="small"><span class="chip">${esc(e.id)}</span> ${esc(e.text)}</div>`).join("")}</details>` : ""}
        ${(d.roles || []).length ? `<details><summary>Team roles this round</summary>${d.roles.map((x) => `<div class="small">${esc(x.member)}: <b>${esc(x.role)}</b></div>`).join("")}</details>` : ""}
        ${d.previous_decision ? `<details open><summary>Your decision before the twist</summary>${fieldList(d.previous_decision)}</details>` : ""}
        ${d.rival ? `<details open><summary>Answer to challenge (${esc(d.rival.name)})</summary>${fieldList(d.rival.content)}</details>` : ""}
        ${(d.challenges_received || []).length ? `<details open><summary>Challenges to your answer</summary>${d.challenges_received.map((c) => `<div class="ar-item"><b>${esc(c.from)}</b>${fieldList(c.content)}</div>`).join("")}</details>` : ""}
        ${d.role ? `<div class="role-brief"><b>Your stakeholder: ${esc(d.role.stakeholder)}</b><p class="small">Objectives: ${esc(d.role.objectives)}</p><p class="small">Constraints: ${esc(d.role.constraints)}</p>${d.partner ? `<p class="small">You negotiate with <b>${esc(d.partner.name)}</b> (${esc(d.partner.stakeholder)}).</p>` : ""}</div>` : ""}
        ${d.consequence ? `<div class="pl-sim"><b>${esc(d.consequence.label)}</b>${d.shock ? `<p class="small">Shock: ${esc(d.shock.title)}. ${esc(d.shock.description)}</p>` : ""}${barList(Object.fromEntries(Object.entries(d.consequence.metrics).map(([k, v]) => [d.model.metric_labels[k], v])), "ar-bar", "Simulated metrics")}<p class="muted small">Model: ${(d.consequence.assumptions || []).map(esc).join(" ")}</p></div>` : ""}
      </div>`;
    }
    if (d.mission && d.session.status !== "ended") roundHtml += `<details class="card"><summary>Your secret mission</summary><p>${esc(d.mission.text)}</p><p class="muted small">Keep it to your team. It's revealed in the debrief.</p></details>`;
    $("#plRound").innerHTML = roundHtml;
    const nowDet = $$("#plRound details"); if (nowDet.length === wasOpen.length) nowDet.forEach((x, i) => { if (wasOpen[i]) x.open = true; });
    bindIdentity();
    // which screen: a new round starts on its brief; a game that ended on the results
    const tk = `${d.session.status}|${d.round_idx}`;
    if (T.tabKey !== tk) {
      const first = T.tabKey === null;
      T.tabKey = tk;
      const hasWork = inRound && ((d.submissions || []).length || (d.draft && Object.keys(d.draft).length) || localStorage.getItem(localDraftKey()));
      T.tab = d.session.status === "ended" ? "more" : first && hasWork ? "answer" : "brief";
      if (!first) say(d.session.status === "ended" ? "The game is over. Results are on the Scores screen." : inRound ? `Round ${d.round_idx + 1} is open: ${r.title}.` : "Waiting for the next round.");
    }
    // form: only rebuilt when the round, stage or submission state changes, so typing is never interrupted
    const key = [d.round_idx, d.stage, d.session.status, (d.submissions || []).length, d.can_revise, d.timer.state, d.escape ? JSON.stringify(d.escape) : ""].join("|"); // not the drafting status: typing must never be interrupted
    if (key !== T.formKey) { T.formKey = key; drawForm(); }
    $("#plShell").dataset.rev = d.session.rev; // the game revision this screen shows (used by checks)
    drawSide();
    const tabs = playTabs();
    if (!tabs.some(([k]) => k === T.tab)) T.tab = "brief";
    $("#plTabs").hidden = d.session.status === "lobby" || d.round_idx < 0;
    $("#plTabs").innerHTML = tabs.map(([k, l, n]) => `<button type="button" data-tab="${k}" aria-pressed="false">${l}${n ? ` <span class="badge" aria-hidden="true">${n}</span><span class="sr-only"> (${n} to do)</span>` : ""}</button>`).join("");
    showTab(T.tab, false);
    offlineBanner();
    const offset = d.timer.server_now - Date.now() / 1000;
    let shown = "";
    timerLoop(() => {
      const el = $("#plTimer"); if (!el) return;
      const rem = remainingOf(d.timer, offset, d.extra_seconds || 0);
      thresholds("play", `${d.round_idx}|${d.timer.deadline_at}|${d.extra_seconds || 0}`, rem);
      const c = clockState(rem, d.timer.state);
      const html = (clockHtml(c) + (d.extra_seconds && rem !== null ? ` <small>(+30s power-up)</small>` : "")) || "";
      if (html !== shown) { shown = html; el.innerHTML = html; el.dataset.state = c.k; el.hidden = !html; }
    });
  }
  function identityPicker(t) {
    return `<details><summary>Customise your team</summary><div class="chips" id="idEm" role="group" aria-label="Team emblem">${(meta && meta.emblems || ["🦅", "🐆", "🚀", "🦉", "🔥", "⭐", "🎯", "💡", "🛡️", "🤝"]).map((e) => `<button type="button" class="chip" data-em="${e}" aria-pressed="${e === t.emblem}">${e}</button>`).join("")}</div>
      <div class="field"><label for="idMotto">Motto</label><input type="text" id="idMotto" maxlength="60" value="${esc(t.motto || "")}"></div><button class="btn ghost" id="idSave">Save</button></details>`;
  }
  function bindIdentity() {
    const b = $("#idSave"); if (!b) return;
    let em = T.d.team.emblem;
    $$("[data-em]").forEach((x) => (x.onclick = () => { em = x.dataset.em; $$("[data-em]").forEach((y) => y.setAttribute("aria-pressed", String(y === x))); }));
    b.onclick = async () => { await papi("/api/arena/play/identity", { method: "PUT", json: { emblem: em, motto: $("#idMotto").value } }, T.token); toast("Saved."); };
  }
  const localDraftKey = () => `arena-draft:${T.code}:${T.d.round_idx}:${T.d.stage}`;

  // The pinned bar: one primary action for the screen you are on, in thumb reach.
  function drawBar() {
    const bar = $("#plBar"), act = $("#plAction"); if (!bar) return;
    const d = T.d;
    let sig = "", html = "";
    const round = d.round && d.session.status === "live" && d.round_idx >= 0;
    if (T.tab === "brief" && round && d.form) { sig = "start"; html = `<button type="button" class="btn block" id="plStart">Start answering${ico("arrow-right")}</button>`; }
    else if (T.tab === "answer" && T.bar && T.bar.canSubmit) { sig = "submit|" + T.bar.label; html = `<button type="button" class="btn block" id="plSubmit">${esc(T.bar.label)}</button>`; }
    bar.hidden = !html && T.tab !== "answer";
    if (T.tab !== "answer") $("#plSavedVis").textContent = "";
    if (sig + T.tab !== T.barSig) { T.barSig = sig + T.tab; act.innerHTML = html; }
    const st = $("#plStart"); if (st) st.onclick = () => { showTab("answer", true); const f = $("#plForm [data-k], #plForm input, #plForm textarea"); if (f) f.focus({ preventScroll: true }); };
    const sb = $("#plSubmit"); if (sb && T.submitFn) sb.onclick = () => T.submitFn(sb);
  }

  function drawForm() {
    const d = T.d, el = $("#plForm");
    T.bar = null;
    if (!d.round || !d.form || d.session.status !== "live") { el.innerHTML = ""; T.submitFn = null; drawBar(); return; }
    if (d.escape) { T.submitFn = null; drawEscape(el); drawBar(); return; }
    const subs = d.submissions.filter((s) => (d.stage === "reply" ? s.kind === "reply" : s.kind === "official"));
    const last = subs[subs.length - 1];
    const closed = d.timer.state !== "open" && !d.revision_requested;
    const canSubmit = !closed && (!last || d.can_revise) && !d.team.disqualified;
    const local = JSON.parse(localStorage.getItem(localDraftKey()) || "null");
    // Same round and stage redrawn (e.g. timer opened or paused): keep what is on screen and where the cursor is.
    const here = `${d.round_idx}|${d.stage}`, onScreen = {};
    let focusKey2 = null, caret = null;
    if (T.formHere === here) {
      $$("[data-k]", el).forEach((i) => (onScreen[i.dataset.k] = i.value));
      $$("input[type=radio]:checked", el).forEach((i) => (onScreen[i.name.replace(/^fl_/, "")] = i.value));
      const al = {}; $$("[data-al]", el).forEach((i) => (al[i.dataset.al] = Number(i.value) || 0));
      if (Object.keys(al).length) onScreen.allocation = al;
      const a = document.activeElement;
      if (a && el.contains(a) && a.dataset.k) { focusKey2 = a.dataset.k; caret = a.selectionStart; }
    }
    T.formHere = here;
    const val = { ...(last ? last.content : {}), ...(d.draft || {}), ...(local && local.saved_at > (d.draft_saved_at || 0) ? local.content : {}), ...onScreen };
    const field = (f) => {
      const v = val[f.key];
      if (f.type === "confidence") return `<fieldset class="field"><legend>${esc(f.label)}</legend><div class="segmented" role="radiogroup">${["low", "medium", "high"].map((x) => `<label><input type="radio" name="fl_${f.key}" value="${x}" ${v === x ? "checked" : ""}> ${x}</label>`).join("")}</div></fieldset>`;
      if (f.type === "option") return `<div class="field"><label for="fl_${f.key}">${esc(f.label)}</label><select id="fl_${f.key}" data-k="${f.key}"><option value="">Choose…</option>${[...d.options, "Our own option"].map((o) => `<option ${v === o ? "selected" : ""}>${esc(o)}</option>`).join("")}</select></div>`;
      if (f.type === "allocation") {
        const a = v || {};
        return `<fieldset class="field"><legend>${esc(f.label)} <span class="hint" id="alSum"></span></legend>${d.levers.map((lv) => `<div class="pl-lever"><label for="al_${lv.id}"><b>${esc(lv.name)}</b><br><small class="muted">${esc(lv.description)}</small></label><input type="number" inputmode="numeric" id="al_${lv.id}" min="0" max="100" step="5" data-al="${lv.id}" value="${a[lv.id] || 0}"><span aria-hidden="true">%</span></div>`).join("")}
          <details><summary>How consequences are simulated</summary><p class="small muted">${(d.model.assumptions || []).map(esc).join(" ")}</p></details></fieldset>`;
      }
      const input = f.type === "text" ? `<input type="text" id="fl_${f.key}" data-k="${f.key}" maxlength="${f.max}" value="${esc(v || "")}" aria-describedby="cc_${f.key}">` : `<textarea id="fl_${f.key}" data-k="${f.key}" maxlength="${f.max}" style="min-height:120px" aria-describedby="cc_${f.key}">${esc(v || "")}</textarea>`;
      return `<div class="field"><label for="fl_${f.key}">${esc(f.label)}${f.required ? "" : ' <span class="hint">(optional)</span>'}</label>${f.hint ? `<div class="hint">${esc(f.hint)}</div>` : ""}${input}<div class="hint cc" id="cc_${f.key}" data-cc="${f.key}"></div></div>`;
    };
    const stateBox = last
      ? `<div class="callout success" id="plReceipt">${ico("check-circle")}<div><b>Submitted</b> ${last.kind === "reply" ? "reply" : "revision " + last.revision} at <b>${hm(last.server_ts)}</b> (server time)${last.complete ? "" : " · marked incomplete"}.${canSubmit ? " You can still send a revision." : closed ? " Your answer is locked in." : ""}</div></div>`
      : closed ? `<div class="callout">${ico(d.timer.state === "paused" ? "pause" : "lock")}<div>${d.timer.state === "paused" ? "The round is paused. Your draft is saved." : "Submissions are closed for this round."}</div></div>` : "";
    el.innerHTML = `<div class="card pl-form">
      ${stateBox}
      ${last && closed ? "" : closed ? "" : ""}
      <fieldset class="pl-fields" ${canSubmit ? "" : "disabled"}><legend class="sr-only">Your team's answer</legend>${d.form.map(field).join("")}</fieldset>
      <div id="plPending"></div></div>`;
    T.bar = { canSubmit, label: last ? "Submit revision" : "Submit answer" };
    if (focusKey2) { const f = el.querySelector(`[data-k="${focusKey2}"]`); if (f && !f.disabled) { f.focus(); try { f.setSelectionRange(caret, caret); } catch (e) { /* not a text field */ } } }
    const collect = () => {
      const c = {};
      $$("[data-k]", el).forEach((i) => (c[i.dataset.k] = i.value));
      d.form.filter((f) => f.type === "confidence").forEach((f) => { const r = $(`[name=fl_${f.key}]:checked`, el); c[f.key] = r ? r.value : ""; });
      if (d.form.some((f) => f.type === "allocation")) { c.allocation = {}; $$("[data-al]", el).forEach((i) => (c.allocation[i.dataset.al] = Number(i.value) || 0)); }
      return c;
    };
    const counters = () => {
      d.form.forEach((f) => { const i = $(`[data-k="${f.key}"]`, el), cc = $(`[data-cc="${f.key}"]`, el); if (i && cc) { const n = i.value.length; cc.textContent = `${n}/${f.max}${f.min && n < f.min ? ` · at least ${f.min}` : ""}`; cc.classList.toggle("short", f.required && n < Math.max(1, f.min)); } });
      const sum = $("#alSum"); if (sum) { const tot = $$("[data-al]", el).reduce((a, i) => a + (Number(i.value) || 0), 0); sum.textContent = tot === 100 ? "Adds up to 100%" : `${tot}% of 100%: must add up to 100%`; sum.className = "hint " + (tot === 100 ? "okmsg" : "badmsg"); }
    };
    counters();
    // "Saved at hh:mm" is announced once per save, never "Saving…" on each keystroke.
    const note = (vis, announce) => { const v = $("#plSavedVis"); if (v) v.innerHTML = vis; if (announce) { const s = $("#plSaved"); if (s) { s.textContent = ""; setTimeout(() => (s.textContent = announce), 60); } } };
    const autosave = () => {
      counters();
      const content = collect();
      localStorage.setItem(localDraftKey(), JSON.stringify({ content, saved_at: Date.now() / 1000 }));
      note("Saving…");
      clearTimeout(T.saveT);
      T.saveT = setTimeout(async () => {
        if (T.d.round_idx !== d.round_idx || T.d.timer.state === "revealed") return; // round has moved on
        try { const r = await papi("/api/arena/play/draft", { method: "PUT", json: { round_idx: d.round_idx, content, stage: d.stage } }, T.token); const msg = `Saved at ${hm(r.saved_at)}`; note(`${ico("check")}${msg}`, msg); }
        catch (e) { const msg = e.status ? "Draft kept on this device" : "Saved on this device; will sync when you're back online"; note(`${ico("alert-triangle")}${esc(msg)}`, msg); }
      }, 1200);
    };
    el.oninput = autosave; el.onchange = autosave;
    T.submitFn = async (sb) => {
      const content = collect();
      const missing = d.form.filter((f) => f.required && f.type !== "allocation" && f.type !== "option" && f.type !== "confidence" && (content[f.key] || "").length < Math.max(1, f.min));
      if (missing.length && !(await confirmDlg({ title: "Submit an incomplete answer?", body: `Some answers look incomplete (${missing.map((f) => f.label).join("; ")}). Incomplete answers can't earn the speed bonus.`, confirmLabel: "Submit anyway", cancelLabel: "Keep editing" }))) return;
      const pending = { round_idx: d.round_idx, stage: d.stage, content, client_key: uid() };
      clearTimeout(T.saveT); // the official answer supersedes any pending draft save
      localStorage.setItem(`arena-pending:${T.code}`, JSON.stringify(pending));
      busy(sb, true, "Submitting…");
      await sendPending(pending, sb);
    };
    drawBar();
    showPending();
  }
  async function sendPending(p, btn) {
    try {
      const r = await papi("/api/arena/play/submit", { method: "POST", json: p }, T.token);
      localStorage.removeItem(`arena-pending:${T.code}`);
      localStorage.removeItem(`arena-draft:${T.code}:${p.round_idx}:${p.stage}`);
      toast(`Submitted at ${hm(r.server_ts)} (server time).${r.missing && r.missing.length ? " Marked incomplete." : ""}`);
      say(`Answer submitted at ${hm(r.server_ts)}.`);
      await refreshPlay(true);
    } catch (e) {
      if (e.status && e.status < 500) { localStorage.removeItem(`arena-pending:${T.code}`); toast(e.message, true); if (btn) busy(btn, false); }
      else { toast("No connection. Your answer is saved on this device and will be sent automatically.", true); if (btn) busy(btn, false); showPending(); }
    }
  }
  function showPending() { const el = $("#plPending"); if (!el) return; const p = localStorage.getItem(`arena-pending:${T.code}`); el.innerHTML = p ? `<div class="callout warn" role="status">${ico("clock")}<div>An answer is waiting to be sent. It will be sent automatically when the connection returns.</div></div>` : ""; }
  function retryPending() { const raw = localStorage.getItem(`arena-pending:${T.code}`); if (raw) sendPending(JSON.parse(raw)); }

  function drawEscape(el) {
    const d = T.d, e = d.escape;
    el.innerHTML = `<div class="card pl-form"><h2 class="h-sm">Evidence Escape</h2>${e.finished ? `<div class="callout success">${ico("check-circle")}<div>Escape submitted.</div></div>` : ""}
      ${e.puzzles.map((p) => `<div class="pl-puzzle ${p.locked ? "locked" : ""} ${p.solved ? "solved" : ""}"><div class="muted small">Puzzle ${p.idx + 1} · ${esc(p.kind.replace(/_/g, " "))}${p.inference ? " · inference" : ""}${p.attempts ? ` · ${plural(p.attempts, "attempt")}` : ""}</div>
        ${p.locked ? `<p>${ico("lock")}Locked until the puzzle before it is solved.</p>` : `<p><b>${esc(p.prompt)}</b></p>${p.hint ? `<div class="callout">${ico("info")}<div>${esc(p.hint)}</div></div>` : ""}
          ${p.done ? `<p class="small">${ico(p.solved ? "check-circle" : "arrow-right")}${p.solved ? "Solved" : "Skipped"}: ${esc(p.answer)}. ${esc(p.explanation)} ${(p.evidence || []).map((x) => `<span class="chip">${esc(x)}</span>`).join("")}</p>` :
            `<div class="pl-opts">${p.options.map((o, j) => `<button type="button" class="btn ghost" data-pz="${p.idx}" data-a="${j}">${esc(o)}</button>`).join("")}</div>${p.attempts >= 3 ? `<button type="button" class="btn ghost small" data-pz="${p.idx}" data-a="-1">Skip (0 points)</button>` : ""}`}`}</div>`).join("")}
      ${!e.finished && e.current > 0 ? `<button type="button" class="btn ghost" id="pzFinish">Finish now</button>` : ""}</div>`;
    $$("[data-pz]", el).forEach((b) => (b.onclick = async () => {
      try {
        const r = await papi("/api/arena/play/puzzle", { method: "POST", json: { round_idx: d.round_idx, puzzle_idx: +b.dataset.pz, answer: +b.dataset.a } }, T.token);
        const msg = r.correct ? "Correct. The next puzzle is unlocked." : r.skipped ? "Skipped." : "Not quite. Check the evidence and try again.";
        toast(msg, !r.correct && !r.skipped); say(msg);
        await refreshPlay(true);
      } catch (err) { toast(err.message, true); }
    }));
    const f = $("#pzFinish"); if (f) f.onclick = async () => { if (!(await confirmDlg({ title: "Finish the escape now?", body: "Unsolved puzzles score 0.", confirmLabel: "Finish now" }))) return; await papi("/api/arena/play/finish-escape", { method: "POST" }, T.token); await refreshPlay(true); };
  }

  function drawSide() {
    const d = T.d;
    let h = "";
    if (d.vote2) h += `<div class="card"><h2 class="h-sm">Second vote: reconsider your decision</h2>${barList(d.vote2.distribution.first || d.vote2.distribution, "ar-bar", "Current votes")}<div class="pl-opts" role="group" aria-label="Your vote">${[...d.options, "Our own option"].map((o) => `<button type="button" class="btn ${d.vote2.my_vote === o ? "" : "ghost"}" data-v2="${esc(o)}" aria-pressed="${d.vote2.my_vote === o}">${esc(o)}</button>`).join("")}</div><div class="field"><label for="v2Why">Why? <span class="hint">(optional, one sentence)</span></label><input type="text" id="v2Why"></div></div>`;
    if (d.audience) h += `<div class="card"><h2 class="h-sm">Audience vote: ${esc(d.audience.category)}</h2><p class="muted small">Separate from academic scores. You can't vote for your own team.</p><div class="pl-opts" role="group" aria-label="Your vote">${d.audience.teams.map((t) => `<button type="button" class="btn ${d.audience.my_vote === t.id ? "" : "ghost"}" data-av="${t.id}" aria-pressed="${d.audience.my_vote === t.id}">${who(t.name, t.emblem, false)}</button>`).join("")}</div></div>`;
    if ((d.powerups || []).length && d.session.status === "live") h += `<details class="card"><summary>Power-ups <span class="muted small">(each once per game)</span></summary>${d.powerups.map((p) => `<div class="pl-pu"><button type="button" class="btn ghost small" data-pu="${p.key}" ${p.used ? "disabled" : ""}>${p.icon ? `<span aria-hidden="true">${p.icon}</span> ` : ""}${esc(p.name)}${p.used ? " (used)" : ""}</button><span class="small muted">${esc(p.rule)}</span></div>`).join("")}</details>`;
    if ((d.results || []).length) h += `<div class="card"><h2 class="h-sm">Your results</h2>${d.results.map((x) => resultCard(x)).join("")}</div>`;
    if (d.awards) h += `<div class="card"><h2 class="h-sm">Final awards</h2><ul class="ar-awards">${d.awards.map((a) => `<li class="${a.team_id === d.team.id ? "mine" : ""}">${ico(a.kind === "achievement" ? "star" : "trophy")}<div><b>${esc(a.title)}</b>: ${esc(a.team)}${a.team_id === d.team.id ? " (you)" : ""}<div class="muted small">${esc(a.why)}</div></div></li>`).join("")}</ul>
      ${d.mission ? `<p class="small">Your secret mission was: <i>${esc(d.mission.text)}</i></p>` : ""}<h3>Reflect as a team</h3><p class="quote">${esc(d.reflection_prompt)}</p><p class="muted small">${esc(d.disclaimer)}</p></div>`;
    if (d.leaderboard) h += `<div class="card"><h2 class="h-sm">Leaderboard</h2>${boardTable(d.leaderboard)}</div>`;
    if ((d.shared_submissions || []).length) h += `<details class="card"><summary>Other teams' answers</summary>${d.shared_submissions.map((x) => `<div class="ar-item"><b>${esc(x.team)}</b>${Object.entries(x.content).map(([k, v]) => `<div class="small"><b>${esc(k)}</b>: ${esc(typeof v === "object" ? JSON.stringify(v) : v)}</div>`).join("")}</div>`).join("")}</details>`;
    if (!h) h = `<div class="card empty">${ico("trophy")}<p>Scores, votes and power-ups appear here during the game.</p></div>`;
    const wasOpen = $$("#plSide details").map((x) => x.open), fk = $("#v2Why") && document.activeElement === $("#v2Why") ? $("#v2Why").value : null;
    $("#plSide").innerHTML = h;
    const nowDet = $$("#plSide details"); if (nowDet.length === wasOpen.length) nowDet.forEach((x, i) => { if (wasOpen[i]) x.open = true; });
    if (fk !== null) { $("#v2Why").value = fk; $("#v2Why").focus(); }
    $$("[data-v2]").forEach((b) => (b.onclick = async () => { await papi("/api/arena/play/vote", { method: "POST", json: { kind: "decision2", target: b.dataset.v2, rationale: $("#v2Why").value } }, T.token); toast("Vote recorded."); say("Vote recorded."); }));
    $$("[data-av]").forEach((b) => (b.onclick = async () => { try { await papi("/api/arena/play/vote", { method: "POST", json: { kind: "audience", target: b.dataset.av } }, T.token); toast("Vote recorded."); say("Vote recorded."); } catch (e) { toast(e.message, true); } }));
    $$("[data-pu]").forEach((b) => (b.onclick = () => usePowerup(b.dataset.pu)));
  }
  function resultCard(x) {
    const s = x.score;
    if (!s) return `<div class="ar-item"><b>${esc(x.title)}</b>: no answer</div>`;
    if (s.status !== "ready") return `<div class="ar-item"><b>${esc(x.title)}</b>: ${s.status === "pending" ? "being scored…" : "awaiting your instructor"}</div>`;
    return `<div class="ar-item"><b>${esc(x.title)}</b>: <b>${s.quality}</b>/100 <span class="status ${s.approved ? "ready" : "neutral"}">${ico(s.approved ? "check-circle" : "clock")}${s.approved ? "Confirmed by your instructor" : "Provisional"}</span>
      <div class="small">${(s.criteria || []).map((c) => `${esc(c.label)} ${c.score}/${c.points}`).join(" · ")}</div>
      ${s.feedback_held ? `<p class="muted small">Written feedback will appear once your instructor has reviewed it.</p>` : `${s.strengths && s.strengths.length ? `<p class="small"><b>What worked:</b> ${s.strengths.map(esc).join(" ")}</p>` : ""}${s.gaps && s.gaps.length ? `<p class="small"><b>To improve:</b> ${s.gaps.map(esc).join(" ")}</p>` : ""}${s.improvement ? `<p class="small"><b>Next step:</b> ${esc(s.improvement)}</p>` : ""}${s.instructor_comment ? `<p class="small"><b>Instructor:</b> ${esc(s.instructor_comment)}</p>` : ""}`}</div>`;
  }
  async function usePowerup(kind) {
    const d = T.d, pu = d.powerups.find((p) => p.key === kind);
    let body = { kind };
    if (kind === "rebuttal") {
      const teams = (d.leaderboard && d.leaderboard.rows || []).filter((r) => r.team_id !== d.team.id);
      if (!teams.length) return toast("No other team to challenge yet.", true);
      const v = await formDlg({ title: "Challenge another team", intro: pu.rule, fields: [{ id: "team", label: "Team", type: "select", options: teams.map((t) => t.name) }, { id: "claim", label: "Their claim you challenge", required: true, max: 300 }, { id: "ev", label: "Your evidence (for example E4: …)", required: true, max: 300 }], ok: "Send challenge" });
      if (!v) return;
      const t = teams.find((x) => x.name === v.team);
      body = { kind, target_team: t.team_id, claim: v.claim, evidence: v.ev };
    } else if (!(await confirmDlg({ title: pu.name, body: `${pu.rule} Use it now?`, confirmLabel: "Use it now" }))) return;
    try {
      const r = await papi("/api/arena/play/powerup", { method: "POST", json: body }, T.token);
      toast(r.clue ? `Clue: ${r.clue}` : r.hint ? `Hint: ${r.hint}` : r.wildcard ? `New wildcard: ${r.wildcard}` : r.extra_seconds ? "30 extra seconds for your team." : "Sent to your instructor.");
      await refreshPlay(true);
    } catch (e) { toast(e.message, true); }
  }

  return { viewSetup, viewHost, viewScreen, viewPlay, viewGames, viewRankings, boardTable };
})();
window.Arena = Arena;
