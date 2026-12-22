"use strict";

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
  const canFullscreen = () => !!(document.fullscreenEnabled && document.documentElement.requestFullscreen);
  async function toggleFullscreen() {
    try { if (document.fullscreenElement) await document.exitFullscreen(); else await document.documentElement.requestFullscreen(); }
    catch { toast("Your browser did not allow full screen. Try the browser's own full screen (F11).", true); }
  }
  // Shown instead of the screen while the first load has not worked yet. Calm: no error text, no alarm.
  function drawConnecting(msg) {
    app.innerHTML = `<div class="ar-screen"><div class="sc-wait" role="status"><h1 class="sc-title">Connecting…</h1><p>${esc(msg || "Waiting for the game. This screen will fill in by itself.")}</p></div></div>`;
  }
  async function viewScreen(sid, key) {
    stageOn();
    const gen = (P.gen = (P.gen || 0) + 1);
    let retry = null, loaded = false;
    const stop = () => { clearTimeout(retry); retry = null; };
    window.addEventListener("hashchange", function off() { stop(); P.gen++; stageOff(); window.removeEventListener("hashchange", off); });
    P.prev = null;
    const load = async () => { const d = await papi(`/api/arena/screen/${sid}?k=${encodeURIComponent(key)}`); if (gen !== P.gen) return; loaded = true; stop(); drawScreen(d, sid, key); return d.rev; };
    // First load: if it fails, say so calmly and try again every 5 seconds until it works or the page is left.
    const attempt = async () => {
      retry = null;
      if (gen !== P.gen || loaded) return;
      try { await load(); }
      catch (e) {
        if (gen !== P.gen || loaded) return;
        if (e.status === 403 || e.status === 404) { drawConnecting("This projector link is not valid any more. Open it again from the host console."); return; }
        drawConnecting("Can't reach the game right now. Trying again every few seconds.");
        retry = setTimeout(attempt, 5000);
      }
    };
    await attempt();
    startLive(sid, `?k=${encodeURIComponent(key)}`, load, "#scConn", 0, 0, true);
  }
  function drawScreen(d, sid, key) {
    const calm = d.calm, r = d.round, b = d.leaderboard;
    Fun.showCard(d.card, d.calm); Fun.showGallery(d.gallery, d.calm, d.gallery_left);
    const rankChange = P.prev && P.prev.rev !== d.rev;
    P.prev = d;
    // big classes (25+ players): a running count instead of name tiles, because names would drop below 32 px
    const many = d.teams.length > 24;
    const subCount = d.teams.filter((x) => x.status === "submitted").length;
    const countLine = (inRound) => many ? `<div class="sc-count">${inRound ? `<b class="tnum">${subCount}</b> of <b class="tnum">${d.teams.length}</b> submitted<div class="sc-meter" aria-hidden="true"><i style="width:${d.teams.length ? (subCount / d.teams.length) * 100 : 0}%"></i></div>` : `<b class="tnum">${d.teams.length}</b> joined`}</div>` : "";
    const tiles = many ? "" : d.teams.map((t) => `<li class="sc-tile sc-${t.status} ${t.disqualified ? "dq" : ""}"><span class="sc-who">${who(t.name, t.emblem, true)}${Fun.badge(t.fun)}</span>${stChip(t.status)}</li>`).join("");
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
      main = `<ol class="sc-podium ${calm ? "" : "anim"}" aria-label="Final top three">${[1, 0, 2].map((i) => top[i] ? `<li class="pod p${i + 1}"><div class="pod-name">${who(top[i].name, top[i].emblem, true)}${Fun.badge(top[i].fun)}</div><div class="pod-bar"><b>${ordinal(i + 1)}</b><span class="tnum">${top[i].total} pts</span></div></li>` : "").join("")}</ol>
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
    const side = `${joinCard}${b && (b.rows || []).length ? `<div class="sc-card sc-board"><div class="sc-label">Leaderboard</div><table class="sc-table"><caption class="sr-only">Leaderboard</caption><thead class="sr-only"><tr><th scope="col">Rank</th><th scope="col">Team</th><th scope="col">Total</th></tr></thead><tbody>${rows.map((x) => `<tr class="${rankChange && !calm && x.movement ? "moved" : ""}"><td class="rk tnum">${x.rank}</td><td class="nm"><span class="sc-who">${who(x.name, x.emblem, false)}${Fun.badge(x.fun)}</span>${x.movement ? mv(x.movement) : ""}</td><td class="tt tnum">${x.total}</td></tr>`).join("")}</tbody></table>${highlights(d)}</div>` : b ? "" : `<div class="sc-card sc-board hidden-board"><div class="sc-label">Leaderboard</div><p>Hidden until the reveal.</p></div>`}
      ${d.audience ? `<div class="sc-card sc-aud"><div class="sc-label">Audience vote: ${esc(d.audience.category || "")}${d.audience.open ? " (open now)" : ""}</div>${(d.audience.votes || []).map((v) => `<div>${esc(v.team)} <b class="tnum">${v.votes}</b></div>`).join("")}</div>` : ""}
      ${(d.feed || []).length ? `<div class="sc-card sc-feed"><div class="sc-label">Activity</div><ul>${(d.feed || []).slice(0, 3).map((f) => `<li><b>${esc(f.team)}</b> ${esc(f.text || "")}${f.excerpt ? `<div class="ex">“${esc(f.excerpt)}”</div>` : ""}</li>`).join("")}</ul></div>` : ""}`;
    const fk = focusKey(document.activeElement);
    app.innerHTML = `<div class="ar-screen ${calm ? "calm" : ""}">
      <header class="sc-head"><div class="sc-heading"><h1 class="sc-title">${esc(d.title)}</h1><div class="sc-sub">${esc(d.case_title)}</div>${canFullscreen() ? `<button type="button" class="btn ghost small sc-fs" id="scFs">${ico("monitor")}Present full screen</button>` : ""}</div><div class="sc-clockwrap"><div class="sc-clock" id="scClock" role="timer" data-state="idle"></div><div id="scConn" class="conn"></div></div></header>
      <div class="sc-body"><div id="scMain" tabindex="-1">${main}</div><aside aria-label="Leaderboard and how to join">${side}</aside></div>
      ${d.spotlight ? `<div class="sc-spot" role="dialog" aria-label="60-second pitch"><div class="sc-label">60-second pitch</div><h2>${who(d.spotlight.team, d.spotlight.emblem, true)}</h2><div class="sc-spotclock tnum" id="scSpot"></div></div>` : ""}
    </div>`;
    const fs = $("#scFs"); if (fs) fs.onclick = toggleFullscreen;
    refocus(fk);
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
