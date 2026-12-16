/* Case Arena: live team competition from a finished case.
   Views: games list (#/arena), set-up (#/case/{id}/arena), game plan + host console (#/arena/{sid}), rankings,
   projector (#/arena/{sid}/screen?k=…) and the team screen (#/play/{CODE}, no account). Live updates come over a
   WebSocket that only announces a new revision; each view then fetches its own data. If the socket drops we poll,
   and team answers are kept locally until the server confirms them.
   Presentation rules for all four modes: tokens only (arena.css), team = colour + shape + name, status = icon + word,
   announcements through a polite live region at round changes and at 1 minute / 10 seconds, never every tick. */
"use strict";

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
  const ico = (n, c = "") => `<svg class="icon${c ? " " + c : ""}" aria-hidden="true"><use href="/static/shared/icons.svg#i-${n}"/></svg>`;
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
  const AR_STATUS_LABEL = { generating: "Drafting the game…", setup: "Ready for you to review", lobby: "Open: students joining", live: "Live", ended: "Finished", failed: "Couldn't draft" };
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
