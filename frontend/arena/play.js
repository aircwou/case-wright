"use strict";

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
  function arShowTab(tab, focus) {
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
      $("#plTabs").addEventListener("click", (e) => { const b = e.target.closest("[data-tab]"); if (b) arShowTab(b.dataset.tab, true); });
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
    arShowTab(T.tab, false);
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
    const st = $("#plStart"); if (st) st.onclick = () => { arShowTab("answer", true); const f = $("#plForm [data-k], #plForm input, #plForm textarea"); if (f) f.focus({ preventScroll: true }); };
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

const Arena = { viewSetup, viewHost, viewScreen, viewPlay, viewGames, viewRankings, boardTable };
window.Arena = Arena;
