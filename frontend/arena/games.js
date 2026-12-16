"use strict";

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
