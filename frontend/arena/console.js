"use strict";

  /* ---- host console: round control | team status | join, timer, connection */
  // One host action at a time. The clicked button shows "Working..." and stays disabled until the server answers,
  // so a second click can never send the same action twice.
  async function act(action, extra = {}, btn = null) {
    if (H.acting) return;
    H.acting = true;
    const b = btn && btn.isConnected ? btn : null;
    if (b) busy(b, true, "Working…");
    let ok = false;
    try { H.s = await api(`/api/arena/sessions/${H.s.id}/action`, { method: "POST", json: { action, ...extra } }); H.bp = H.s.blueprint; ok = true; }
    catch (e) { toast(e.message || "That didn't work. Check your connection and try again.", true); }
    finally {
      H.acting = false;
      if (b && b.isConnected) busy(b, false); // after a success the console is redrawn below, so this only matters on failure
      if (ok) drawConsole();
    }
  }
  // Run one request from a button in a dialog or card: busy while it runs, a plain message if it fails.
  async function hostCall(btn, path, json, okMsg, what) {
    if (btn.disabled) return false;
    busy(btn, true, "Working…");
    try { await api(`/api/arena/sessions/${H.s.id}/${path}`, { method: "POST", ...(json ? { json } : {}) }); if (okMsg) toast(okMsg); return true; }
    catch (e) { busy(btn, false); toast(`${what} didn't go through. ${e.message || "Check your connection and try again."}`, true); return false; }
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
          ${s.status === "ended" && ((s.leaderboard || {}).rows || []).filter((r) => !r.disqualified && r.rank === 1).length ? `<p class="ar-winner">${ico("trophy")} <b>Winner: ${((s.leaderboard || {}).rows || []).filter((r) => !r.disqualified && r.rank === 1).map((r) => esc(r.name)).join(", ")}</b> <span class="muted">The full leaderboard is on the right.</span></p>` : ""}
          <div class="ar-teams-head"><h2 id="arTeamsH">${bp.settings.play_mode === "individual" ? `Players (${tl.length}/${bp.settings.max_players})` : `Teams (${tl.length}/${bp.settings.teams})`}</h2>
            <p class="muted small ar-counts">${rnd && s.status === "live" ? `${counts.submitted || 0} submitted · ${counts.drafting || 0} drafting · ${(counts.not_started || 0) + (counts.waiting || 0)} not started` : `${tl.length} joined`}</p></div>
          ${Fun.toggle(s.fun_gallery)}
          ${tl.length ? `<ul class="ar-teamgrid" aria-label="Team status">${tl.map((t) => `<li class="ar-team ${t.disqualified ? "dq" : ""}" data-status="${t.status}">
            <div class="ar-team-top"><span class="who">${who(t.name, t.emblem, true)}${t.shown && t.shown !== t.name ? ` <span class="muted small">shown as ${esc(t.shown)}</span>` : ""}${Fun.badge(t.fun)}${Fun.chip(t)}</span>${t.disqualified ? `<span class="status failed">${ico("alert-triangle")}Paused</span>` : stChip(t.status)}</div>
            <div class="muted small">${plural(t.members.length, "member")}${t.members.length ? ": " + t.members.map((x) => esc(x.display_name || "?")).join(", ") : ""} · PIN <code>${t.pin}</code></div>
            ${t.submissions.length ? `<div class="muted small">${t.submissions.map((x) => `${x.kind === "reply" ? "Reply" : "Answer " + x.revision} at ${fmtTime(x.server_ts)}${x.complete ? "" : " (incomplete)"}`).join("<br>")}</div>` : ""}
            <div class="ar-score">${t.effective ? (t.effective.status === "ready" ? `<b class="tnum">${t.effective.quality}</b><span class="muted small">/100 · ${esc(t.effective.source)}${t.effective.approved ? " · approved" : ""}</span>` : `<span class="muted small">${t.effective.status === "pending" ? "<span class='spinner dark' aria-hidden='true'></span> Evaluating…" : "Scoring failed"}</span>`) : `<span class="muted small">No score yet</span>`}</div>
            <div class="ar-team-act">${t.submissions.length ? `<button type="button" class="btn ghost small" data-review="${t.id}">Review<span class="sr-only"> ${esc(t.name)}'s answer</span></button>` : ""}${Fun.on() && !Fun.closed(s.fun_gallery) ? `<button type="button" class="btn ghost small" data-fun="${t.id}" aria-label="Roast ${esc(t.name)}">😏 Roast</button>` : ""}<button type="button" class="btn ghost small icon-only" data-more="${t.id}" aria-label="More actions for ${esc(t.name)}">${ico("more-horizontal")}</button></div></li>`).join("")}</ul>`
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
            <p class="muted small">On the projector screen, choose “Present full screen”. Press Esc to leave it.</p>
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
      act(a, a === "extend" ? { seconds: 60 } : {}, b);
    }));
    const aud = $("#arAud");
    if (aud) aud.onclick = async () => {
      const v = await formDlg({ title: "Audience vote", intro: "Students vote on their phones. Scores are not affected.", fields: [{ id: "cat", label: "Vote category", value: "Most persuasive pitch", required: true, max: 80 }], ok: "Open the vote" });
      if (v) act("audience_open", { category: v.cat });
    };
    const calm = $("#arCalm"); if (calm) calm.onchange = (e) => act("settings", { settings: { calm: e.target.checked } });
    $$("[data-review]").forEach((b) => (b.onclick = () => reviewDialog(b.dataset.review)));
    $$("[data-more]").forEach((b) => (b.onclick = () => teamDialog(b.dataset.more)));
    Fun.wireGallery(`/api/arena/sessions/${H.s.id}/gallery`, api, refreshHost);
    const fo = $("#funOn"); if (fo) fo.onchange = () => { Fun.set(fo.checked); refreshHost(); };
    $$("[data-fun]").forEach((b) => (b.onclick = () => {
      const t = H.s.teams_detail.find((x) => x.id === b.dataset.fun); if (!t) return;
      Fun.menu({ name: t.name, shown: t.shown, fun: t.fun, url: `/api/arena/sessions/${H.s.id}/teams/${t.id}/fun`, api, done: refreshHost });
    }));
    $$("[data-reb]").forEach((b) => (b.onclick = async () => { if (await hostCall(b, `rebuttals/${b.dataset.reb}`, { accept: b.dataset.ok === "1" }, "", "That decision")) refreshHost().catch(() => {}); }));
    const pr = $("#arPrintRes"); if (pr) pr.onclick = () => window.print();
    const rd = $("#arDebrief"); if (rd) rd.onclick = async () => { if (await hostCall(rd, "debrief", null, "", "The debrief")) refreshHost().catch(() => {}); };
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
    const toggle = (action, attr) => (b) => (b.onclick = async () => { if (await hostCall(b, "action", { action, submission_id: b.dataset[attr], on: b.dataset.on === "1" }, "", "That change")) done(); });
    $$("[data-hide]").forEach(toggle("hide_submission", "hide"));
    $$("[data-exc]").forEach(toggle("approve_excerpt", "exc"));
    const ap = $("#ovApprove"); if (ap) ap.onclick = async () => { if (await hostCall(ap, `scores/${eff.id}/approve`, { comment: $("#ovC").value }, "Score approved.", "Approving the score")) done(); };
    const sv = $("#ovSave"); if (sv) sv.onclick = async () => {
      const crit = Object.fromEntries($$("[data-ov]").map((i) => [i.dataset.ov, Number(i.value)]));
      if (await hostCall(sv, "override", { submission_id: sub.id, criteria: crit, comment: $("#ovC").value }, "Override saved. The AI score is kept in the audit trail.", "Saving the override")) done();
    };
    const re = $("#ovRe"); re.onclick = async () => { if (await hostCall(re, "reevaluate", { submission_id: sub.id }, "Re-evaluating…", "Re-scoring")) done(); };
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
