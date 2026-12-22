/* Live quiz: a Kahoot-style class game made from a finished case.
   Views: list (#/quiz), set-up (#/case/{id}/quiz), editor (#/quiz/{id}/edit), host console (#/quiz/{id}),
   projector (#/quiz/{id}/screen?k=...) and the player's phone (#/quiz-play/{CODE}, no account).
   Live updates come over a WebSocket that only announces a new revision; each view then fetches its own data and falls
   back to polling if the socket drops. All timing is the server's: the clocks here only show it.
   Presentation: every answer is colour + shape + words, a countdown is words + a bar, results are icon + word. */
"use strict";

const Quiz = (() => {
  const SHAPES = ["circle", "square", "triangle", "diamond"];
  const LETTERS = ["A", "B", "C", "D"];
  const STATUS = {
    generating: ["queued", "refresh", "Writing questions"], setup: ["warn", "edit", "Needs your review"], lobby: ["running", "users", "Open for players"],
    question: ["running", "play", "Question running"], reveal: ["running", "play", "Showing the answer"], board: ["running", "play", "Showing the leaderboard"],
    finished: ["ready", "check-circle", "Finished"],
  };
  const ico = (n, c = "") => `<svg class="icon${c ? " " + c : ""}" aria-hidden="true"><use href="/static/shared/icons.svg#i-${n}"/></svg>`;
  const badge = (s) => { const m = STATUS[s] || ["neutral", "circle", s]; return `<span class="status ${m[0]}">${ico(m[1])}${esc(m[2])}</span>`; };
  const ordinal = (n) => { const v = n % 100; return n + (["th", "st", "nd", "rd"][(v - 20) % 10] || ["th", "st", "nd", "rd"][v] || "th"); };
  const plural = (n, one, many) => `${n} ${n === 1 ? one : many || one + "s"}`;
  const say = (m) => { if (window.UI && UI.announce) UI.announce(m); };
  const fmtDate = (t) => (t ? new Date(t * 1000).toLocaleDateString(undefined, { day: "numeric", month: "short" }) + ", " + new Date(t * 1000).toLocaleTimeString(undefined, { hour: "2-digit", minute: "2-digit" }) : "");

  /* ------------------------------------------------------------------ public requests (players and the projector are not signed in) */
  async function pub(path, { method = "GET", json, token, timeout = 12000 } = {}) {
    const headers = {};
    if (json !== undefined) headers["Content-Type"] = "application/json";
    if (token) headers["X-Quiz-Player"] = token;
    const ctl = new AbortController(), timer = setTimeout(() => ctl.abort(), timeout);
    let r;
    try { r = await fetch(path, { method, headers, body: json !== undefined ? JSON.stringify(json) : undefined, credentials: "same-origin", cache: "no-store", signal: ctl.signal }); }
    catch { const e = new Error("Can't reach the server. Check your connection; this page keeps trying."); e.net = true; throw e; }
    finally { clearTimeout(timer); }
    const data = await r.json().catch(() => null);
    if (!r.ok) {
      let m = data && data.detail;
      if (Array.isArray(m)) m = "Check what you typed and try again.";
      if (!m) m = r.status === 429 ? "Too many requests. Wait a few seconds and try again." : "Something went wrong. Try again.";
      const e = new Error(m); e.status = r.status; throw e;
    }
    return data;
  }

  /* ------------------------------------------------------------------ live updates: a socket that announces revisions, polling if it drops */
  function watch(sid, query, load, nav, setConn, fast) {
    let ws = null, stopped = false, rev = null, retry = 0, ok = false, n = 0, last = 0;
    const alive = () => !stopped && state.nav === nav;
    const kick = () => { if (alive() && Date.now() - last > 400) { last = Date.now(); load().catch(() => {}); } };
    function open() {
      if (!alive()) return;
      try { ws = new WebSocket(`${location.protocol === "https:" ? "wss" : "ws"}://${location.host}/ws/quiz/${sid}${query}`); } catch { return; }
      ws.onopen = () => { ok = true; retry = 0; setConn(true); };
      ws.onmessage = (e) => { try { const m = JSON.parse(e.data); if (m.rev !== rev) { rev = m.rev; kick(); } } catch { /* ignore */ } };
      ws.onclose = () => { ok = false; setConn(false); if (alive()) setTimeout(open, Math.min(15000, 1000 * 2 ** retry++)); };
      ws.onerror = () => { try { ws.close(); } catch { /* ignore */ } };
    }
    const iv = setInterval(() => {
      if (!alive()) { stopped = true; clearInterval(iv); try { ws && ws.close(); } catch { /* ignore */ } return; }
      n++;
      if ((!ok && n % 3 === 0) || n % 15 === 0 || (fast && fast() && n % 2 === 0)) kick();
    }, 1000);
    const vis = () => { if (document.visibilityState === "visible") kick(); };
    document.addEventListener("visibilitychange", vis);
    window.addEventListener("online", kick);
    setConn(false);
    open();
    return { kick };
  }

  /* The countdown: words and a bar, never colour alone. `get()` gives {deadline_at, offset, limit, grace, key}. */
  function clock(nav, get, onDue) {
    let fired = "";
    const iv = setInterval(() => {
      if (state.nav !== nav) return clearInterval(iv);
      const t = get(), tx = $("#qzTime");
      if (!t || !tx) return;
      const rem = t.deadline_at - (Date.now() / 1000 + t.offset);
      tx.textContent = `${Math.max(0, Math.ceil(rem))}`;
      const bar = $("#qzBar");
      if (bar) bar.style.setProperty("--p", Math.max(0, Math.min(1, rem / t.limit)).toFixed(3));
      const stage = $(".qz-stage");
      if (stage) stage.classList.toggle("low", rem <= 5);
      const box = $("#qzClock");
      if (box) { box.classList.toggle("low", rem <= 5); const w = $("#qzClockWord"); if (w) w.textContent = rem <= 0 ? "Time is up" : rem <= 5 ? "Hurry" : "seconds left"; }
      if (rem < -(t.grace + 0.2) && fired !== t.key) { fired = t.key; setTimeout(onDue, Math.random() * 600); }
    }, 250);
  }
  const timerOf = (d) => (d.timer ? { ...d.timer, offset: d.server_now - Date.now() / 1000, key: `${d.session ? d.session.q_idx : d.q_idx}:${d.timer.started_at}` } : null);
  const clockHtml = (d) => (d.timer ? `<div class="qz-clock" id="qzClock">${ico("clock")}<span class="qz-secs tnum" id="qzTime">${Math.max(0, Math.ceil(d.timer.deadline_at - d.server_now))}</span><span id="qzClockWord">seconds left</span></div>
    <div class="qz-bar" aria-hidden="true"><i id="qzBar" style="--p:${Math.max(0, Math.min(1, (d.timer.deadline_at - d.server_now) / d.timer.limit)).toFixed(3)}"></i></div>` : "");

  const tile = (i, text, extra = "", cls = "") => `<${extra.tag || "div"} class="qz-opt qz-c${i} ${cls}"${extra.attrs || ""}><span class="qz-shape" aria-hidden="true">${ico(SHAPES[i])}</span><span class="qz-letter" aria-hidden="true">${LETTERS[i]}</span><span class="qz-txt">${esc(text)}</span>${extra.after ? `<span class="qz-meta">${extra.after}</span>` : ""}</${extra.tag || "div"}>`;
  const distRow = (n, total) => `<span class="qz-dist"><span class="qz-meter" aria-hidden="true"><i style="width:${total ? Math.round((n / total) * 100) : 0}%"></i></span><b class="tnum">${n}</b><span class="sr-only"> ${n === 1 ? "player" : "players"}</span></span>`;
  const moveHtml = (m) => (m > 0 ? `<span class="qz-mv up">${ico("arrow-up")}<span>up ${m}</span></span>` : m < 0 ? `<span class="qz-mv down">${ico("arrow-down")}<span>down ${-m}</span></span>` : "");
  const connHtml = (on) => (on ? `${ico("check-circle")} Live updates on` : `${ico("refresh")} Checking for changes every few seconds`);
  const setConn = (on) => { const el = $("#qzConn"); if (el) { el.innerHTML = connHtml(on); el.classList.toggle("off", !on); } };

  /* ================================================================== list */
  async function viewList() {
    const list = await api("/api/quiz/sessions");
    app.innerHTML = `${hero("Live quizzes", { sub: "Fast question-and-answer games for your class, written from a case. Students join with a code on their phones.",
      after: `<div class="hero-actions"><a class="btn" href="#/cases">${ico("plus")} Choose a case</a></div>` })}
      <div class="card">${list.length ? `<div class="ar-list">${list.map((g) => `<div class="case-item"><div><a href="#/quiz/${esc(g.id)}">${esc(g.title)}</a>
        <div class="small muted">${esc(g.case_title)} · ${plural(g.questions, "question")} · ${plural(g.players, "player")} · ${esc(fmtDate(g.created_at))}${g.status === "lobby" || g.status === "question" || g.status === "reveal" || g.status === "board" ? ` · code <b>${esc(g.code)}</b>` : ""}</div></div>
        ${badge(g.status)}<button class="btn quiet danger small" type="button" data-del="${esc(g.id)}" aria-label="Delete ${esc(g.title)}">${ico("trash")}</button></div>`).join("")}</div>`
        : UI.empty({ icon: "bar-chart", title: "No live quizzes yet", text: "Open a finished case, choose Teach this case, then Run a live quiz.", action: UI.button({ text: "Choose a case", href: "#/cases" }) })}</div>`;
    $$("[data-del]").forEach((b) => (b.onclick = async () => {
      if (!(await ask("This deletes the quiz, its players and their answers. This cannot be undone.", { title: "Delete this quiz?" }))) return;
      try { await api(`/api/quiz/sessions/${b.dataset.del}`, { method: "DELETE" }); toast("Quiz deleted."); viewList(); } catch (e) { toast(e.message, true); }
    }));
  }

  /* ================================================================== set-up: choose, then write */
  async function viewSetup(cid) {
    const [c, meta, prev] = await Promise.all([api(`/api/cases/${cid}`), api("/api/quiz/meta"), api(`/api/cases/${cid}/quiz`).catch(() => [])]);
    if (c.status !== "ready") { app.innerHTML = `${hero("Run a live quiz")}<div class="card">${UI.callout("warn", "This case is not finished yet. Come back when it is ready.")}</div>`; return; }
    const demo = state.status && state.status.demo_mode;
    const radio = (name, vals, def, unit) => `<div class="qz-choices" role="radiogroup" aria-labelledby="l-${name}">${vals.map((v) => `<label class="tile${v === def ? " on" : ""}"><input class="sr-only" type="radio" name="${name}" value="${v}"${v === def ? " checked" : ""}><strong>${v}</strong><span class="small">${unit}</span></label>`).join("")}</div>`;
    app.innerHTML = `${hero("Run a live quiz", { crumbs: [["My cases", "#/cases"], [c.title, `#/case/${cid}`], ["Live quiz"]], sub: "Casewright writes the questions from the student version of your case. You review and edit every question before anyone joins." })}
      <form class="card narrow" id="qzForm" novalidate>
        <h2 id="l-count">How many questions?</h2>${radio("count", meta.counts, 10, "questions")}
        <h2 id="l-time" class="qz-gap">How long for each question?</h2>${radio("time_limit", meta.times, 20, "seconds")}
        <div class="field qz-gap"><label for="qzTitle">Quiz name <span class="muted">(optional)</span></label><input id="qzTitle" type="text" maxlength="120" placeholder="Live quiz: ${esc(c.title).slice(0, 60)}"></div>
        ${demo ? UI.callout("info", "Demo mode is on, so these are sample questions built from the case without AI.") : UI.callout("info", "The questions are an AI-written draft, written only from the student version of the case. Check each one before you play.")}
        <div class="actions"><button class="btn" id="go" type="submit">${ico("sparkles")} Write the questions</button></div>
      </form>
      ${prev.length ? `<section class="card" aria-labelledby="h-prev"><h2 id="h-prev">Earlier quizzes from this case</h2><ul class="plain-list">${prev.map((g) => `<li><a href="#/quiz/${esc(g.id)}">${esc(g.title)}</a> <span class="small muted">${esc(fmtDate(g.created_at))} · ${plural(g.players, "player")}</span> ${badge(g.status)}</li>`).join("")}</ul></section>` : ""}`;
    $$("#qzForm input[type=radio]").forEach((r) => (r.onchange = () => $$(`#qzForm input[name="${r.name}"]`).forEach((x) => x.closest(".tile").classList.toggle("on", x.checked))));
    $("#qzForm").onsubmit = async (e) => {
      e.preventDefault();
      const b = $("#go");
      busy(b, true, "Starting…");
      try {
        const r = await api(`/api/cases/${cid}/quiz`, { method: "POST", json: { count: +$("input[name=count]:checked").value, time_limit: +$("input[name=time_limit]:checked").value, title: $("#qzTitle").value.trim() } });
        location.hash = `#/quiz/${r.id}/edit`;
      } catch (err) { busy(b, false); toast(err.message, true); }
    };
  }

  /* ================================================================== editor */
  const blank = () => ({ id: "", type: "multiple_choice", text: "", options: ["", "", "", ""], correct: 0, explanation: "", difficulty: "medium", time: 20 });
  async function viewEdit(sid) {
    const nav = state.nav;
    let d = await api(`/api/quiz/sessions/${sid}`);
    if (d.status !== "generating" && d.status !== "setup") { location.hash = `#/quiz/${sid}`; return; }
    if (d.status === "generating") {
      app.innerHTML = `${hero("Writing your questions", { crumbs: [["Live quizzes", "#/quiz"], [d.title]] })}<div class="card narrow qz-wait" role="status">
        <span class="spinner dark" aria-hidden="true"></span><h2>Writing ${plural(d.settings.count || 10, "question")}…</h2>
        <p class="muted" id="qzNotice">${esc(d.notice || "This usually takes under a minute. You can leave this page; the quiz will be waiting in your list.")}</p><div class="progress indeterminate" aria-hidden="true"><div></div></div></div>`;
      const tick = async () => {
        if (state.nav !== nav) return;
        try { d = await api(`/api/quiz/sessions/${sid}`); } catch { /* try again */ }
        if (state.nav !== nav) return;
        if (d.status !== "generating") { announce("The questions are ready to review."); return viewEdit(sid); }
        const n = $("#qzNotice"); if (n && d.notice) n.textContent = d.notice;
        setTimeout(tick, 2000);
      };
      setTimeout(tick, 1500);
      return;
    }
    let qs = d.question_list.map((q) => ({ ...q, options: q.options.slice() }));
    let rev = d.rev, dirty = false, timer = null, saving = false;
    const status = (msg, kind) => { const el = $("#qzSave"); if (el) { el.textContent = msg; el.className = `small ${kind || "muted"}`; } };
    const problem = (q, i) => (!q.text.trim() ? `Question ${i + 1}: write the question.` : q.type !== "true_false" && q.options.some((o) => !o.trim()) ? `Question ${i + 1}: fill in every answer option, or remove the empty one.` : "");
    async function save(now) {
      clearTimeout(timer);
      const bad = qs.map(problem).find(Boolean);
      if (bad) { status(`Not saved yet. ${bad}`, "warn-text"); if (now) toast(bad, true); return false; }
      if (!qs.length) { status("Not saved yet. Add at least one question.", "warn-text"); return false; }
      if (saving) { timer = setTimeout(() => save(now), 400); return false; }
      saving = true; status("Saving…");
      try {
        const r = await api(`/api/quiz/sessions/${sid}/questions`, { method: "PUT", json: { questions: qs.map(({ id, type, text, options, correct, explanation, difficulty, time }) => ({ id, type, text, options, correct, explanation, difficulty, time })), rev } });
        rev = r.rev; dirty = false; r.questions.forEach((q, i) => (qs[i].id = q.id));
        status(`Saved at ${new Date().toLocaleTimeString(undefined, { hour: "2-digit", minute: "2-digit" })}`); return true;
      } catch (e) { status(e.message, "warn-text"); if (now) toast(e.message, true); return false; }
      finally { saving = false; }
    }
    const later = () => { dirty = true; status("Unsaved changes"); clearTimeout(timer); timer = setTimeout(() => save(false), 1500); };
    function draw(focus) {
      app.innerHTML = `${hero(d.title, { crumbs: [["Live quizzes", "#/quiz"], [d.title]], sub: `${plural(qs.length, "question")}. Edit the text, choose the correct answer, change the time or reorder. Students see none of this until you start.`,
        after: `<div class="hero-actions"><button class="btn" id="qzOpen" type="button">${ico("users")} Open lobby</button></div>` })}
        ${d.error ? UI.callout("danger", `${esc(d.error)} <button class="btn small" id="qzAgain" type="button">Write the questions again</button>`, { title: "The questions could not be written." }) : ""}
        ${d.demo ? UI.callout("info", "Demo mode: these are sample questions built from the case, not AI-written.") : UI.callout("info", "AI-written draft. Check every question and answer before you play.")}
        <p class="small" id="qzSave" role="status" aria-live="polite"></p>
        <ol class="qz-edit" id="qzList">${qs.map(qCard).join("")}</ol>
        <div class="actions"><button class="btn ghost" id="qzAdd" type="button">${ico("plus")} Add a question</button>${qs.length >= 30 ? "" : ""}</div>`;
      wire(); if (focus) { const el = $(focus); if (el) el.focus(); }
    }
    const qCard = (q, i) => {
      const tf = q.type === "true_false";
      return `<li class="card qz-q" data-i="${i}" aria-labelledby="qh${i}"><div class="qz-qhead"><h2 id="qh${i}">Question ${i + 1}</h2>
        <div class="qz-tools">${UI.button({ iconOnly: true, small: true, variant: "ghost", icon: "arrow-up", label: `Move question ${i + 1} up`, disabled: i === 0, attrs: { "data-mv": -1 } })}${UI.button({ iconOnly: true, small: true, variant: "ghost", icon: "arrow-down", label: `Move question ${i + 1} down`, disabled: i === qs.length - 1, attrs: { "data-mv": 1 } })}
        ${UI.button({ small: true, variant: "ghost", icon: "refresh", text: "Rewrite", label: `Rewrite question ${i + 1} with AI`, attrs: { "data-re": 1 } })}${UI.button({ small: true, variant: "quiet danger", icon: "trash", text: "Delete", label: `Delete question ${i + 1}`, attrs: { "data-rm": 1 } })}</div></div>
        <div class="field"><label for="qt${i}">Question</label><textarea id="qt${i}" rows="2" maxlength="300" data-f="text">${esc(q.text)}</textarea></div>
        <div class="row"><div class="field"><label for="qy${i}">Type</label><select id="qy${i}" data-f="type"><option value="multiple_choice"${tf ? "" : " selected"}>Multiple choice</option><option value="true_false"${tf ? " selected" : ""}>True or false</option></select></div>
        <div class="field"><label for="qs${i}">Time to answer</label><select id="qs${i}" data-f="time">${[10, 20, 30, 60].concat([10, 20, 30, 60].includes(q.time) ? [] : [q.time]).sort((a, b) => a - b).map((t) => `<option value="${t}"${t === q.time ? " selected" : ""}>${t} seconds</option>`).join("")}</select></div></div>
        <fieldset class="qz-opts"><legend>Answers: choose the correct one</legend>${q.options.map((o, k) => `<div class="qz-optrow qz-c${k}"><input type="radio" name="qc${i}" id="qr${i}-${k}" value="${k}"${q.correct === k ? " checked" : ""} data-f="correct" aria-label="Option ${LETTERS[k]} is correct"><span class="qz-shape" aria-hidden="true">${ico(SHAPES[k])}</span>
          ${tf ? `<span class="qz-fixed">${esc(o)}</span>` : `<input type="text" id="qo${i}-${k}" maxlength="120" value="${esc(o)}" data-f="opt" data-k="${k}" aria-label="Option ${LETTERS[k]}">${q.options.length > 2 ? UI.button({ iconOnly: true, small: true, variant: "quiet", icon: "x", label: `Remove option ${LETTERS[k]}`, attrs: { "data-ro": k } }) : ""}`}</div>`).join("")}
          ${!tf && q.options.length < 4 ? `<button class="btn quiet small" type="button" data-ao="1">${ico("plus")} Add an option</button>` : ""}</fieldset>
        <div class="field"><label for="qe${i}">Explanation shown after the answer <span class="muted">(optional)</span></label><textarea id="qe${i}" rows="2" maxlength="400" data-f="explanation">${esc(q.explanation)}</textarea></div></li>`;
    };
    function wire() {
      $("#qzAdd").onclick = () => { qs.push({ ...blank(), time: d.settings.time_limit || 20 }); later(); draw(`#qt${qs.length - 1}`); announce(`Question ${qs.length} added.`); };
      const again = $("#qzAgain"); if (again) again.onclick = async () => { try { await api(`/api/quiz/sessions/${sid}/regenerate`, { method: "POST" }); viewEdit(sid); } catch (e) { toast(e.message, true); } };
      $("#qzOpen").onclick = async () => {
        const b = $("#qzOpen"); busy(b, true, "Opening…");
        if (dirty || true) { if (!(await save(true))) { busy(b, false); return; } }
        try { await api(`/api/quiz/sessions/${sid}/open`, { method: "POST" }); location.hash = `#/quiz/${sid}`; } catch (e) { busy(b, false); toast(e.message, true); }
      };
      $$("#qzList .qz-q").forEach((card) => {
        const i = +card.dataset.i, q = qs[i];
        card.addEventListener("input", (e) => {
          const f = e.target.dataset.f; if (!f || f === "type" || f === "time" || f === "correct") return;
          if (f === "opt") q.options[+e.target.dataset.k] = e.target.value; else q[f] = e.target.value;
          later();
        });
        card.addEventListener("change", (e) => {
          const f = e.target.dataset.f;
          if (f === "correct") { q.correct = +e.target.value; later(); }
          else if (f === "time") { q.time = +e.target.value; later(); }
          else if (f === "type") { q.type = e.target.value; q.options = q.type === "true_false" ? ["True", "False"] : ["", "", "", ""]; q.correct = 0; later(); draw(`#qy${i}`); }
        });
        card.addEventListener("click", async (e) => {
          const b = e.target.closest("button"); if (!b) return;
          if (b.dataset.mv) { move(i, +b.dataset.mv, b); }
          else if (b.dataset.rm) {
            if (!(await ask(`Question ${i + 1} will be removed from this quiz.`, { title: `Delete question ${i + 1}?` }))) return;
            qs.splice(i, 1); later(); draw(qs.length ? `#qt${Math.min(i, qs.length - 1)}` : "#qzAdd"); announce(`Question ${i + 1} deleted.`);
          } else if (b.dataset.ro) { const k = +b.dataset.ro; q.options.splice(k, 1); if (q.correct >= k && q.correct > 0) q.correct--; later(); draw(`#qo${i}-0`); }
          else if (b.dataset.ao) { q.options.push(""); later(); draw(`#qo${i}-${q.options.length - 1}`); }
          else if (b.dataset.re) {
            if (!(await save(true))) return;
            busy(b, true, "Writing…");
            try { const r = await api(`/api/quiz/sessions/${sid}/questions/${i}/regenerate`, { method: "POST" }); rev = r.rev; qs[i] = r.question; draw(`#qt${i}`); announce(`Question ${i + 1} rewritten.`); }
            catch (err) { busy(b, false); toast(err.message, true); }
          }
        });
        card.addEventListener("keydown", (e) => { if (e.altKey && (e.key === "ArrowUp" || e.key === "ArrowDown")) { e.preventDefault(); move(i, e.key === "ArrowUp" ? -1 : 1); } });
      });
    }
    function move(i, by, btn) {
      const j = i + by; if (j < 0 || j >= qs.length) return;
      [qs[i], qs[j]] = [qs[j], qs[i]]; later();
      const dir = by < 0 ? "up" : "down";
      draw(`#qzList [data-i="${j}"] [data-mv="${by}"]:not([disabled])` ); announce(`Question moved ${dir} to position ${j + 1}.`);
      if (!$(`#qzList [data-i="${j}"] [data-mv="${by}"]:not([disabled])`)) $(`#qh${j}`)?.closest(".qz-q")?.querySelector("textarea")?.focus();
    }
    window.addEventListener("beforeunload", function warn(e) { if (state.nav !== nav) return window.removeEventListener("beforeunload", warn); if (dirty) { e.preventDefault(); e.returnValue = ""; } });
    draw();
  }

  /* ================================================================== host console */
  async function viewHost(sid) {
    const nav = state.nav;
    let d = await api(`/api/quiz/sessions/${sid}`);
    if (d.status === "generating" || d.status === "setup") { location.hash = `#/quiz/${sid}/edit`; return; }
    let key = "", listSig = "";
    const screenUrl = () => `${location.origin}/#/quiz/${sid}/screen?k=${d.screen_key}`;
    const shown = (st) => d.status === st;
    const last = () => d.question && d.question.index + 1 >= d.questions;
    const primary = () => ({ lobby: ["start", "play", "Start the quiz", d.players < 1], question: ["reveal", "check-circle", "Show the answer"], reveal: ["leaderboard", "bar-chart", "Show the leaderboard"],
      board: ["next", "arrow-right", last() ? "Finish and show the podium" : "Next question"] }[d.status]);
    function playersHtml() {
      return d.players_list && d.players_list.length ? `<ul class="qz-players">${d.players_list.map((p) => `<li><span class="qz-pname">${esc(p.name)}${p.shown && p.shown !== p.name ? ` <span class="muted small">shown as ${esc(p.shown)}</span>` : ""}${Fun.badge(p.fun)}${Fun.chip(p)}</span>${d.status === "lobby" ? "" : `<span class="tnum small muted">${p.score} points</span>`}${d.status === "question" ? `<span class="small ${p.answered ? "" : "muted"}">${ico(p.answered ? "check" : "clock")} ${p.answered ? "Answered" : "Waiting"}</span>` : ""}
        ${Fun.on() && !Fun.closed(d.fun_gallery) ? `<button class="btn quiet small" type="button" data-fun="${esc(p.id)}" aria-label="Roast ${esc(p.name)}">😏 Roast</button>` : ""}
        ${d.status === "finished" ? "" : `<button class="btn quiet danger small" type="button" data-rm="${esc(p.id)}" aria-label="Remove ${esc(p.name)}">${ico("x")}</button>`}</li>`).join("")}</ul>` : `<p class="muted">Nobody has joined yet.</p>`;
    }
    function boardHtml(rows) {
      return `<ol class="qz-board">${rows.slice(0, 10).map((r) => `<li><span class="qz-rank tnum">${esc(ordinal(r.rank))}</span><span class="qz-pname">${esc(r.name)}${Fun.badge(r.fun)}</span>${moveHtml(r.moved)}<b class="tnum">${r.score}</b></li>`).join("")}</ol>`;
    }
    function draw() {
      const q = d.question, p = primary();
      const sig = [d.status, d.q_idx, d.rev].join("|");
      key = sig;
      const top = `${hero(d.title, { crumbs: [["Live quizzes", "#/quiz"], [d.title]], sub: d.case_title, after: `<div class="hero-actions">${badge(d.status)}
        ${d.status !== "finished" ? `<a class="btn ghost" href="#/quiz/${esc(sid)}/screen?k=${esc(d.screen_key)}" target="_blank" rel="noopener">${ico("monitor")} Open projector screen</a>` : `<a class="btn ghost" href="/api/quiz/sessions/${esc(sid)}/export.csv">${ico("download")} Download results (CSV)</a>`}</div>` })}`;
      let body = "";
      if (shown("lobby")) {
        body = `<section class="card qz-join" aria-labelledby="h-join"><div><h2 id="h-join">Students join with this code</h2><div class="qz-code" aria-label="Join code ${esc(d.code).split("").join(" ")}">${esc(d.code)}</div>
          <p class="small muted">Students scan the QR code, or go to <b>${esc(d.join_url.replace(/\/#.*/, ""))}/#/quiz-play</b> and type the code. Direct link: <a href="${esc(d.join_url)}" target="_blank" rel="noopener">${esc(d.join_url)}</a></p></div>
          <img class="qz-qr" src="/api/quiz/sessions/${esc(sid)}/qr.svg" width="200" height="200" alt="QR code to join the quiz"></section>
          <section class="card" aria-labelledby="h-pl"><h2 id="h-pl">Players: <span id="qzJoined" class="tnum">${d.players}</span> of ${d.max_players}</h2>${Fun.toggle(d.fun_gallery)}<div id="qzPlayers">${playersHtml()}</div></section>`;
      } else if (shown("question") || shown("reveal")) {
        body = `<section class="card" aria-labelledby="h-q"><p class="arena-kicker">Question ${q.index + 1} of ${q.total}</p><h2 id="h-q" class="qz-qtext">${esc(q.text)}</h2>
          ${shown("question") ? `<div class="qz-hostclock">${clockHtml(d)}</div>` : ""}
          <div class="qz-opts-host">${q.options.map((o, i) => tile(i, o, { after: (i === q.correct ? `<span class="qz-ok">${ico("check-circle")}<b>Correct</b></span>` : "") + (shown("reveal") ? distRow(d.distribution[i], d.answered) : "") }, i === q.correct ? "is-correct" : "")).join("")}</div>
          <p class="qz-answered" id="qzAnsweredLine"><b class="tnum" id="qzAnswered">${d.answered}</b> of <b class="tnum" id="qzOf">${d.players}</b> answered</p>
          ${shown("reveal") && q.explanation ? `<p class="qz-expl">${ico("info")} ${esc(q.explanation)}</p>` : ""}</section>`;
      } else if (shown("board")) {
        body = `<section class="card" aria-labelledby="h-lb"><h2 id="h-lb">Leaderboard after question ${d.question.index + 1}</h2>${boardHtml(d.leaderboard)}</section>`;
      } else {
        const win = (d.leaderboard || []).filter((r) => r.rank === 1);
        body = `<section class="card" aria-labelledby="h-fin"><h2 id="h-fin">Final results</h2>${win.length && win[0].score > 0 ? `<p class="qz-winner">${ico("trophy")} <b>Winner${win.length > 1 ? "s" : ""}: ${win.map((r) => esc(r.name)).join(", ")}</b> <span class="tnum muted">${win[0].score} points</span></p>` : ""}${d.leaderboard.length ? boardHtml(d.leaderboard) : `<p class="muted">Nobody played.</p>`}</section>`;
      }
      const actions = d.status === "finished" ? `<div class="actions"><a class="btn" href="#/quiz">Back to live quizzes</a></div>` : `<div class="actions qz-actions">${p ? `<button class="btn qz-main" id="qzMain" type="button"${p[3] ? " disabled" : ""}>${ico(p[1])} ${p[2]}</button>` : ""}
        ${shown("reveal") ? `<button class="btn ghost" id="qzNext" type="button">${ico("arrow-right")} ${last() ? "Finish the quiz" : "Next question"}</button>` : ""}
        ${shown("question") ? `<button class="btn ghost" id="qzSkip" type="button">${ico("arrow-right")} Skip this question</button>` : ""}
        <button class="btn ghost danger" id="qzEnd" type="button">${ico("stop")} End the quiz</button></div>
        ${shown("lobby") && d.players < 1 ? `<p class="small muted">The Start button wakes up when the first player joins.</p>` : ""}`;
      // The player list, Fun mode and the gallery stay available in every state, including after the game has ended.
      const playersCard = shown("lobby") || !d.players_list ? "" : `<section class="card" aria-labelledby="h-pl2"><h2 id="h-pl2">Players: <span class="tnum">${d.players}</span></h2>${Fun.toggle(d.fun_gallery)}<div id="qzPlayers">${playersHtml()}</div></section>`;
      app.innerHTML = `${top}<p class="small qz-conn" id="qzConn" role="status"></p>${body}${d.status === "finished" ? playersCard + actions : actions + playersCard}
        <details class="card qz-keys"><summary>Keyboard shortcuts</summary><dl class="ar-dl"><dt><kbd>N</kbd></dt><dd>The big button: start, show the answer, show the leaderboard, next question</dd><dt><kbd>L</kbd></dt><dd>Show the leaderboard (after the answer)</dd><dt><kbd>S</kbd></dt><dd>Skip the question that is running</dd><dt><kbd>E</kbd></dt><dd>End the quiz (asks first)</dd></dl></details>`;
      wire(); setConn(wsOn);
    }
    let wsOn = false, busyNow = false;
    async function act(action) {
      if (busyNow) return; busyNow = true;
      document.querySelectorAll(".qz-actions .btn").forEach((b) => (b.disabled = true));
      try { d = await api(`/api/quiz/sessions/${sid}/action`, { method: "POST", json: { action, rev: d.rev } }); phaseSay(); draw(); $("#qzMain")?.focus(); }
      catch (e) { toast(e.message, true); await refresh(); }
      finally { busyNow = false; }
    }
    const endQuiz = async () => { if (await ask("Players see the final results and no more questions are asked.", { title: "End the quiz now?", confirmLabel: "End the quiz" })) act("end"); };
    function wire() {
      const m = $("#qzMain"); if (m) m.onclick = () => act(primary()[0]);
      const n = $("#qzNext"); if (n) n.onclick = () => act("next");
      const s = $("#qzSkip"); if (s) s.onclick = () => act("skip");
      const e = $("#qzEnd"); if (e) e.onclick = endQuiz;
      Fun.wireGallery(`/api/quiz/sessions/${sid}/gallery`, api, refresh);
      const fo = $("#funOn"); if (fo) fo.onchange = () => { Fun.set(fo.checked); listSig = ""; const box = $("#qzPlayers"); if (box) { box.innerHTML = playersHtml(); wire(); } };
      $$("[data-fun]").forEach((b) => (b.onclick = () => {
        const p = d.players_list.find((x) => x.id === b.dataset.fun); if (!p) return;
        Fun.menu({ name: p.name, shown: p.shown, fun: p.fun, url: `/api/quiz/sessions/${sid}/players/${p.id}/fun`, api, done: refresh });
      }));
      $$("[data-rm]").forEach((b) => (b.onclick = async () => { try { await api(`/api/quiz/sessions/${sid}/players/${b.dataset.rm}`, { method: "DELETE" }); announce("Player removed."); refresh(); } catch (er) { toast(er.message, true); } }));
    }
    let said = "";
    function phaseSay() {
      const m = d.status === "question" ? `Question ${d.question.index + 1} of ${d.question.total} is open.` : d.status === "reveal" ? "The answer is shown." : d.status === "board" ? "The leaderboard is shown." : d.status === "finished" ? "The quiz is finished." : d.status === "lobby" ? "The lobby is open." : "";
      if (m && m !== said + "") { said = m; say(m); }
    }
    async function refresh() {
      const nd = await api(`/api/quiz/sessions/${sid}`);
      if (state.nav !== nav) return;
      const changed = [nd.status, nd.q_idx, nd.rev].join("|") !== key;
      d = nd;
      if (changed) { phaseSay(); draw(); return; }
      const set = (id, v) => { const el = $(id); if (el && el.textContent !== String(v)) el.textContent = v; };
      set("#qzAnswered", d.answered); set("#qzOf", d.players); set("#qzJoined", d.players);
      const sig = (d.players_list || []).map((p) => p.id + p.answered + (p.shown || "") + (p.fun ? p.fun.stamp : "") + (p.suggest ? 1 : 0)).join() + Fun.on();
      if (sig !== listSig && $("#qzPlayers") && !$("#qzPlayers").contains(document.activeElement)) { listSig = sig; $("#qzPlayers").innerHTML = playersHtml(); wire(); }
      const mm = $("#qzMain"); if (mm && d.status === "lobby") mm.disabled = d.players < 1;
    }
    document.addEventListener("keydown", function keys(e) {
      if (state.nav !== nav) return document.removeEventListener("keydown", keys);
      if (e.ctrlKey || e.metaKey || e.altKey || /^(INPUT|TEXTAREA|SELECT)$/.test(e.target.tagName) || document.querySelector("dialog[open]")) return;
      const k = e.key.toLowerCase(), p = primary();
      if (k === "n" && p && !p[3]) act(p[0]); else if (k === "l" && d.status === "reveal") act("leaderboard"); else if (k === "s" && d.status === "question") act("skip"); else if (k === "e" && d.status !== "finished") endQuiz();
    });
    draw(); phaseSay();
    clock(nav, () => (d.status === "question" ? timerOf(d) : null), refresh);
    watch(sid, "", refresh, nav, (on) => { wsOn = on; setConn(on); }, () => d.status === "lobby" || d.status === "question");
  }

  /* ================================================================== projector */
  const STAGE = { on: false, theme: null };
  function stageOn() {
    const root = document.documentElement;
    if (!STAGE.on) { STAGE.on = true; STAGE.theme = root.getAttribute("data-theme"); }
    root.setAttribute("data-theme", "dark");
    document.body.classList.add("quiz-screen");
  }
  function stageOff() {
    if (!STAGE.on) return;
    STAGE.on = false;
    const root = document.documentElement;
    if (STAGE.theme === null) root.removeAttribute("data-theme"); else root.setAttribute("data-theme", STAGE.theme);
    document.body.classList.remove("quiz-screen");
  }
  /* Text length decides the size: long questions and long answers step down so everything fits, and nothing goes below 34 u. */
  const fitQ = (t) => (t.length > 150 ? "s" : t.length > 85 ? "m" : "l");
  const fitO = (o) => { const n = Math.max(...o.map((x) => x.length)); return n > 90 ? "xs" : n > 55 ? "s" : n > 28 ? "m" : "l"; };
  const fmt = (n) => Number(n || 0).toLocaleString();
  // Confetti for the final podium: 44 pieces with fixed, spread-out values (no randomness, so every room sees the same burst).
  const confetti = () => `<div class="stg-confetti" aria-hidden="true">${Array.from({ length: 44 }, (_, i) => {
    const x = (i * 23 + (i % 3) * 7) % 100, s = ((i * 37) % 21) - 10;
    return `<i style="--x:${x}%;--s:${s}vw;--r:${(i % 2 ? 1 : -1) * (360 + (i * 53) % 540)}deg;--d:${(2000 + (i * 61) % 900)}ms;--t:${(2600 + (i * 97) % 1800)}ms;--cf:var(--sg-${["gold", "brand", "ok", "silver", "bronze", "warn"][i % 6]})"></i>`;
  }).join("")}</div>`;
  const ratio = (a, b) => (b > 0 ? Math.max(0, Math.min(1, a / b)) : 0);
  /* One answer block. `mode` is "" while the question runs, then "correct" or "wrong" once it is revealed. */
  const stageTile = (i, text, mode, n, of) => `<div class="qz-opt qz-c${i}${mode ? ` is-${mode}` : ""}"><span class="qz-shape" aria-hidden="true">${ico(SHAPES[i])}</span><span class="qz-letter" aria-hidden="true">${LETTERS[i]}</span><span class="qz-txt">${esc(text)}</span>${mode
    ? `<span class="qz-meta">${mode === "correct" ? `<span class="stg-ok">${ico("check-circle")}<span>Correct</span></span>` : "<span></span>"}<span class="stg-n"><b class="tnum">${n}</b><span class="sr-only"> ${n === 1 ? "player" : "players"}</span></span></span><span class="stg-meter" aria-hidden="true"><i style="--p:${ratio(n, of).toFixed(3)}"></i></span>` : ""}</div>`;
  /* The name wall: names that are new fade in, the rest are left alone, so a redraw never makes the whole wall flicker. */
  function syncNames(ul, names) {
    const want = new Set(names);
    const have = new Map([...ul.children].map((li) => [li.firstChild ? li.firstChild.textContent : "", li]));
    have.forEach((li, n) => { if (!want.has(n)) li.remove(); });
    [...names].reverse().forEach((n) => { if (!have.has(n)) { const li = document.createElement("li"); li.textContent = n; li.className = "new"; ul.prepend(li); } });
  }
  async function viewScreen(sid, k) {
    const nav = state.nav;
    stageOn();
    window.addEventListener("hashchange", function off() { stageOff(); window.removeEventListener("hashchange", off); });
    const kq = `?k=${encodeURIComponent(k)}`;
    let d = null, key = "", on = false, late = false, lateTimer = null;
    /* Link status: a quiet green dot while live updates work; words only if the link has been down for a few seconds. */
    const connInner = () => (on ? `<span class="stg-dot" aria-hidden="true"></span><span class="sr-only">Live updates on</span>` : late ? `${ico("refresh")}<span>Reconnecting…</span>` : "");
    const conn = () => `<p class="qz-conn${!on && late ? " off" : ""}" id="qzConn" role="status">${connInner()}</p>`;
    const setLive = (v) => {
      on = v; clearTimeout(lateTimer); late = false;
      if (!v) lateTimer = setTimeout(() => { late = true; paintConn(); }, 4000);
      paintConn();
    };
    function paintConn() { const el = $("#qzConn"); if (el) { el.innerHTML = connInner(); el.classList.toggle("off", !on && late); } }
    const host = () => d.join_url.replace(/\/#.*/, "").replace(/^https?:\/\//, "");
    const joinInfo = () => `<p class="stg-join"><span>Join at <b>${esc(host())}</b></span><span>Code <b class="mono">${esc(d.code)}</b></span></p>`;
    const answeredHtml = () => `<p class="qz-answered"><span class="stg-ans" aria-hidden="true"><i id="qzAnsBar" style="--p:${ratio(d.answered, d.players).toFixed(3)}"></i></span><span><b class="tnum" id="qzAnswered">${d.answered}</b> of <b class="tnum" id="qzOf">${d.players}</b> answered</span></p>`;
    const load = async () => { d = await pub(`/api/quiz/screen/${sid}${kq}`); if (state.nav === nav) draw(); };
    try { await load(); } catch (e) { app.innerHTML = `<div class="qz-stage"><h1 class="stg-err">${esc(e.message)}</h1></div>`; return; }
    function draw() {
      Fun.showCard(d.card); Fun.showGallery(d.gallery, false, d.gallery_left);
      const sig = [d.status, d.q_idx, d.rev].join("|"), q = d.question;
      if (sig === key) { // same screen: only the live numbers change
        const set = (id, v) => { const el = $(id); if (el && el.textContent !== String(v)) el.textContent = v; };
        set("#qzAnswered", d.answered); set("#qzOf", d.players); set("#qzJoined", d.players);
        const ab = $("#qzAnsBar"); if (ab) ab.style.setProperty("--p", ratio(d.answered, d.players).toFixed(3));
        const nm = $("#qzNames"); if (nm && d.status === "lobby") { syncNames(nm, d.names || []); Fun.markWall(nm, d.marks); }
        return;
      }
      key = sig;
      let cls = "", main = "";
      if (d.status === "lobby") {
        cls = "st-lobby";
        main = `<div class="lob-main"><div><p class="lob-title">${esc(d.title)}</p><h1 class="lob-h">Join on your phone</h1>
          <p class="lob-how">Scan the code, or go to <b>${esc(d.join_url.replace(/^https?:\/\//, ""))}</b></p>
          <div class="qz-code xl" aria-label="Join code ${esc(d.code).split("").join(" ")}">${esc(d.code)}</div></div>
          <img class="qz-qr xl" src="/api/quiz/screen/${esc(sid)}/qr.svg${kq}" width="420" height="420" alt="QR code to join the quiz"></div>
          <section class="lob-who" aria-label="Players who have joined"><p class="lob-count"><span><b class="tnum" id="qzJoined">${d.players}</b> joined</span><span class="wait">Waiting for your teacher to start</span></p>
          <ul class="qz-names" id="qzNames">${(d.names || []).map((n) => `<li>${esc(n)}</li>`).join("")}</ul></section>
          <footer class="stg-foot"><span></span>${conn()}</footer>`;
      } else if (d.status === "question" || d.status === "reveal") {
        const rev = d.status === "reveal", o = q.options, t = d.timer;
        cls = rev ? "st-reveal" : "st-question";
        main = `${!rev && t ? `<div class="qz-bar" aria-hidden="true"><i id="qzBar" style="--p:${ratio(t.deadline_at - d.server_now, t.limit).toFixed(3)}"></i></div>` : ""}
          <header class="stg-head"><p class="stg-count">Question ${q.index + 1} of ${q.total}</p>${rev ? `<p class="stg-tag">${ico("check-circle")}<span>Answer</span></p>` : t ? `<div class="qz-clock" id="qzClock"><span class="qz-secs tnum" id="qzTime">${Math.max(0, Math.ceil(t.deadline_at - d.server_now))}</span><span id="qzClockWord">seconds left</span></div>` : ""}</header>
          <h1 class="qz-qtext fit-${fitQ(q.text)}">${esc(q.text)}</h1>
          <div class="qz-grid n${o.length} fit-${fitO(o)}">${o.map((x, i) => stageTile(i, x, rev ? (i === q.correct ? "correct" : "wrong") : "", rev ? d.distribution[i] : 0, d.answered)).join("")}</div>
          ${rev && q.explanation ? `<p class="qz-expl">${ico("info")}<span>${esc(q.explanation)}</span></p>` : ""}
          <footer class="stg-foot">${rev ? `<p class="qz-answered"><span><b class="tnum">${d.answered}</b> of <b class="tnum">${d.players}</b> answered</span></p>` : answeredHtml()}${joinInfo()}${conn()}</footer>`;
      } else if (d.status === "board") {
        const rows = (d.leaderboard || []).slice(0, 7), top = Math.max(1, ...rows.map((r) => r.score));
        cls = "st-board";
        main = `<header class="stg-head"><div><h1 class="stg-title">Leaderboard</h1><p class="stg-count">After question ${q.index + 1} of ${q.total}</p></div></header>
          <ol class="qz-board big" style="--rows:${Math.max(1, rows.length)}">${rows.map((r) => `<li style="--p:${(r.score / top).toFixed(3)}"><span class="qz-rank tnum">${esc(ordinal(r.rank))}</span><span class="qz-pname">${esc(r.name)}${Fun.badge(r.fun)}</span>${moveHtml(r.moved)}${r.gain ? `<span class="stg-gain tnum">+${fmt(r.gain)}</span>` : ""}<b class="tnum">${fmt(r.score)}</b></li>`).join("")}</ol>
          <footer class="stg-foot"><span></span>${joinInfo()}${conn()}</footer>`;
      } else if (d.status === "finished") {
        const pod = d.podium || [], place = (r) => `<li class="qz-pod p${Math.min(r.rank, 3)}"><span class="qz-medal">${ico("trophy")}<b>${esc(ordinal(r.rank))}</b></span><span class="qz-pname">${esc(r.name)}${Fun.badge(r.fun)}</span><b class="tnum">${fmt(r.score)}</b></li>`;
        const ordered = [pod.find((r) => r.rank === 2), pod.find((r) => r.rank === 1), pod.find((r) => r.rank === 3)].filter(Boolean);
        const rest = (d.leaderboard || []).filter((r) => r.rank > 3).slice(0, 6);
        cls = "st-done";
        main = `<header class="stg-head"><h1 class="stg-title">${pod.length ? "Final results" : "The quiz has finished"}</h1></header>
          ${pod.length ? `<ol class="qz-podium">${(pod.length > 3 ? pod : ordered).map(place).join("")}</ol>` : ""}
          ${rest.length ? `<ul class="stg-rest">${rest.map((r) => `<li>${esc(ordinal(r.rank))} ${esc(r.name)}<b class="tnum">${fmt(r.score)}</b></li>`).join("")}</ul>` : ""}
          <footer class="stg-foot"><span></span>${conn()}</footer>${pod.length ? confetti() : ""}`;
      }
      app.innerHTML = `<div class="qz-stage ${cls}">${main}</div>`;
      Fun.markWall($("#qzNames"), d.marks);
      if (d.status === "question") say(`Question ${q.index + 1}: ${q.text}`);
    }
    draw();
    clock(nav, () => (d.status === "question" ? timerOf(d) : null), load);
    watch(sid, kq, load, nav, setLive, () => d.status === "lobby" || d.status === "question");
  }

  /* ================================================================== a player's phone */
  const keyOf = (code) => `qz:${code}`;
  const saved = (code) => { try { return JSON.parse(localStorage.getItem(keyOf(code))); } catch { return null; } };
  async function viewPlay(codeIn) {
    const nav = state.nav;
    const code = (codeIn || "").trim();
    document.title = "Live quiz · Casewright";
    if (code.length === 6 && saved(code)) return play(code, saved(code), nav);
    return joinForm(code, nav);
  }
  async function joinForm(code, nav, note) {
    let info = null, err = note || "";
    if (/^\d{6}$/.test(code)) { try { info = await pub(`/api/quiz/lookup/${code}`); } catch (e) { err = e.message; code = ""; } }
    app.innerHTML = `<div class="qz-play"><h1>Join a live quiz</h1>${info ? `<p class="muted">${esc(info.title)}</p>` : `<p class="muted">Type the 6-digit code from the classroom screen.</p>`}
      <form id="qzJoin" novalidate>${info ? "" : `<div class="field"><label for="qzCode">Quiz code</label><input id="qzCode" inputmode="numeric" pattern="[0-9]*" maxlength="6" autocomplete="off" aria-describedby="qzErr" value="${esc(code)}"></div>`}
        <div class="field"><label for="qzName">Your nickname</label><input id="qzName" maxlength="24" autocomplete="off" autocapitalize="words" aria-describedby="qzErr qzHint"><p class="hint small muted" id="qzHint">Up to 24 characters. Your teacher and classmates will see it.</p></div>
        <div class="field-error" id="qzErr" role="alert">${esc(err)}</div>
        <button class="btn block" id="qzGo" type="submit">Join the quiz</button></form>
      ${info ? `<p class="small muted">${esc(info.privacy)}</p>` : ""}</div>`;
    $("#qzJoin").onsubmit = async (e) => {
      e.preventDefault();
      const c = info ? code : ($("#qzCode").value.trim()), name = $("#qzName").value.trim(), er = $("#qzErr");
      if (!/^\d{6}$/.test(c)) { er.textContent = "Type the 6-digit code shown on the classroom screen."; $("#qzCode")?.focus(); return; }
      if (!name) { er.textContent = "Type a nickname to join."; $("#qzName").focus(); return; }
      const b = $("#qzGo"); busy(b, true, "Joining…");
      try {
        const r = await pub("/api/quiz/join", { method: "POST", json: { code: c, name } });
        try { localStorage.setItem(keyOf(c), JSON.stringify({ token: r.token, name: r.player.name })); } catch { /* private mode: still plays, but not after a reload */ }
        history.replaceState(null, "", `#/quiz-play/${c}`);
        play(c, { token: r.token, name: r.player.name }, state.nav);
      } catch (x) { busy(b, false); er.textContent = x.message; }
    };
    ($("#qzCode") || $("#qzName")).focus();
  }
  async function play(code, me, nav) {
    let d = null, key = "", sid = null, chosen = null, chosenQ = -1, sent = false, note = "", on = false, off = 0;   // chosen belongs to question chosenQ
    const load = async () => {
      try { d = await pub("/api/quiz/play", { token: me.token }); off = 0; }
      catch (e) {
        if (e.status === 401 || e.status === 410) { try { localStorage.removeItem(keyOf(code)); } catch { /* ignore */ } if (state.nav === nav) joinForm(code, nav, e.status === 410 ? "This quiz has ended." : "Please join again. Your teacher may have restarted the quiz or removed this nickname."); return; }
        if (state.nav === nav) { off++; const c = $("#qzOffline"); if (c) c.hidden = false; }
        throw e;
      }
      if (state.nav !== nav) return;
      const c = $("#qzOffline"); if (c) c.hidden = true;
      if (!sid) { sid = d.session.id; watch(sid, `?t=${encodeURIComponent(me.token)}`, load, nav, (v) => { on = v; }, null); }
      draw();
    };
    function header() { return `<header class="qz-phead"><span class="qz-who">${ico("user")}<b>${esc(d.player.name)}</b></span><span class="tnum"><b>${d.player.score}</b> points</span></header><p class="qz-offline" id="qzOffline" role="status" hidden>${ico("alert-triangle")} Connection lost. Trying again…</p>`; }
    let saidNote = "";
    function draw() {
      const s = d.session, q = d.question, r = d.result, st = s.status;
      const sig = [st, s.q_idx, d.my_choice, chosen, sent, note, r ? 1 : 0, s.rev].join("|");
      if (sig === key) { const t = $("#qzPlayersN"); if (t) t.textContent = plural(d.players, "player"); return; }
      const newQ = !key.startsWith(`${st}|${s.q_idx}|`) ;
      key = sig;
      if (note !== saidNote) { saidNote = note; if (note) say(note); }   // the status line below is not live, so a message is read out once
      let main = "";
      if (st === "lobby") {
        main = `<div class="qz-msg">${ico("users", "lg")}<h1>You're in</h1><p>Look at the classroom screen. The quiz starts when your teacher is ready.</p><p class="muted" id="qzPlayersN">${plural(d.players, "player")}</p></div>`;
      } else if (st === "question" && q) {
        if (chosenQ !== q.index) { chosen = null; chosenQ = -1; sent = false; note = ""; }   // a new question: nothing is chosen yet
        if (d.my_choice !== null && chosen === null) { chosen = d.my_choice; chosenQ = q.index; sent = true; }
        const done = chosen !== null;
        main = `<div class="qz-qtop"><p class="qz-kicker">Question ${q.index + 1} of ${q.total}</p>${clockHtml(d)}</div><h1 class="qz-qtext">${esc(q.text)}</h1>
          <div class="qz-answers" role="group" aria-label="Answers">${q.options.map((o, i) => tile(i, o, { tag: "button", attrs: ` type="button" data-c="${i}" aria-pressed="${chosen === i}"${done ? " disabled" : ""}`, after: chosen === i ? `<span class="qz-ok">${ico("lock")}<b>${sent ? "Locked in" : note ? "Too late" : "Sending…"}</b></span>` : "" }, chosen === i ? "is-chosen" : "")).join("")}</div>
          <p class="qz-status" id="qzStatus">${done ? (sent ? `${ico("lock")} Answer locked in. Waiting for everyone else.` : esc(note) || `${ico("refresh")} Sending your answer…`) : esc(note)}</p>`;
        if (newQ) say(`Question ${q.index + 1} of ${q.total}. ${q.text}`);
      } else if ((st === "reveal" || st === "board") && q && r) {
        const word = !r.answered ? "No answer" : r.correct ? "Correct" : "Incorrect", icn = !r.answered ? "clock" : r.correct ? "check-circle" : "x";
        main = `<div class="qz-result ${r.correct ? "right" : "wrong"}"><div class="qz-verdict">${ico(icn, "lg")}<h1>${word}</h1></div>${r.correct ? `<p class="qz-pts tnum">+${r.points} points</p>` : ""}
          ${r.streak > 1 ? `<p>${ico("activity")} ${r.streak} correct in a row</p>` : ""}
          <p class="qz-rankline">${d.player.rank ? `You are ${ordinal(d.player.rank)} of ${plural(d.players, "player")}` : ""} ${moveHtml(r.moved)}</p>
          ${!r.correct ? `<p class="qz-corr"><b>Correct answer:</b> ${LETTERS[q.correct]}. ${esc(q.options[q.correct])}</p>` : ""}${q.explanation ? `<p class="qz-expl">${ico("info")} ${esc(q.explanation)}</p>` : ""}</div>
          ${st === "board" && d.leaderboard ? `<ol class="qz-board">${d.leaderboard.map((x) => `<li><span class="qz-rank tnum">${esc(ordinal(x.rank))}</span><span class="qz-pname">${esc(x.name)}${Fun.badge(x.fun)}</span><b class="tnum">${x.score}</b></li>`).join("")}</ol>` : ""}
          <p class="muted qz-wait2">Waiting for the next question.</p>`;
        if (newQ) say(`${word}. ${r.correct ? `${r.points} points. ` : ""}${d.player.rank ? `You are ${ordinal(d.player.rank)}.` : ""}`);
      } else if (st === "finished") {
        const f = d.final;
        main = `<div class="qz-result"><div class="qz-verdict">${ico("trophy", "lg")}<h1>${d.player.rank ? `You finished ${ordinal(d.player.rank)}` : "The quiz is over"}</h1></div><p class="qz-pts tnum">${d.player.score} points</p><p>${f.correct} of ${f.of} correct</p>
          <ol class="qz-board">${f.podium.map((x) => `<li><span class="qz-rank tnum">${esc(ordinal(x.rank))}</span><span class="qz-pname">${esc(x.name)}${Fun.badge(x.fun)}</span><b class="tnum">${x.score}</b></li>`).join("")}</ol><p class="muted">Thanks for playing. Ask your teacher for a new code to play again.</p></div>`;
        if (newQ) say(`The quiz is over. You finished ${d.player.rank ? ordinal(d.player.rank) : ""} with ${d.player.score} points.`);
      } else main = `<div class="qz-msg"><h1>Waiting</h1><p>The quiz will continue in a moment.</p></div>`;
      app.innerHTML = `<div class="qz-play">${header()}${main}</div>`;
      if (st !== "question") { chosen = null; chosenQ = -1; sent = false; note = ""; }
      $$("[data-c]").forEach((b) => (b.onclick = () => answer(+b.dataset.c, q)));
    }
    /* The tap shows at once ("Sending…"), then "Locked in" when the server has it. A slow or lost request is tried again by
       itself (the server takes one answer per question, so a repeat is safe) instead of un-choosing the answer. */
    async function answer(i, q) {
      if (chosen !== null) return;
      chosen = i; chosenQ = q.index; sent = false; note = ""; draw();
      for (let n = 0; ; n++) {
        if (state.nav !== nav || chosenQ !== q.index) return;     // the player left, or the question moved on
        try { await pub("/api/quiz/answer", { method: "POST", json: { q_index: q.index, choice: i }, token: me.token, timeout: 6000 }); break; }
        catch (e) {
          if (e.status === 409 && /already/i.test(e.message)) break;                       // an earlier try got through
          if (e.status === 409) { note = e.message; draw(); return; }                       // too late: the question closed
          const again = !e.status || e.status >= 500 || e.status === 429;
          if (!again || n >= 8) { chosen = null; chosenQ = -1; note = `${e.message} Tap your answer again.`; draw(); return; }
          await new Promise((ok) => setTimeout(ok, Math.min(1500, 300 * (n + 1))));
        }
      }
      if (state.nav !== nav || chosenQ !== q.index) return;
      sent = true; note = ""; draw(); say("Answer locked in.");
    }
    clock(nav, () => (d && d.session.status === "question" ? { ...d.timer, offset: d.server_now - Date.now() / 1000, key: `${d.session.q_idx}:${d.timer.started_at}` } : null), () => load().catch(() => {}));
    try { await load(); } catch { app.innerHTML = `<div class="qz-play"><div class="qz-msg"><h1>Can't reach the quiz</h1><p>Check your connection. This page keeps trying.</p></div></div>`; const iv = setInterval(() => { if (state.nav !== nav) return clearInterval(iv); load().then(() => clearInterval(iv)).catch(() => {}); }, 3000); }
  }

  return { viewList, viewSetup, viewEdit, viewHost, viewScreen, viewPlay };
})();
