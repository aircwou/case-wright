"use strict";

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
        <details id="arAdv"><summary>Advanced options <span class="muted small">(leaderboard, power-ups, votes, projector, extra time)</span></summary>${advSw.map(sw).join("")}
          <div class="field"><label for="arTf">Extra time for everyone</label><select id="arTf" aria-describedby="arTfH">${[[1, "Standard time"], [1.5, "Half as long again (x1.5)"], [2, "Twice as long (x2)"]].map(([v, l]) => `<option value="${v}" ${Number(st.time_factor || 1) === v ? "selected" : ""}>${l}</option>`).join("")}</select><div class="hint" id="arTfH">Makes every round timer longer for the whole class. Use it if some students need more time to read or type. Scoring is not affected.</div></div></details>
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
    $("#arTf").onchange = (e) => { st.time_factor = Number(e.target.value); touch(); };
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
