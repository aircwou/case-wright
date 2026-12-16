"use strict";

/* ------------------------------------------------------------------ Method 2: monitor */
async function viewMonitor() {
  const nav = state.nav;
  await loadStatus();
  const [wls, events] = await Promise.all([api("/api/watchlists"), api("/api/events?status=new")]);
  if (nav !== state.nav) return;
  const next = state.status.next_scan ? when(state.status.next_scan) : null;
  app.innerHTML = `${hero("Case ideas", { sub: `Casewright checks the news every ${state.status.scan_hours} hours for events that would make strong cases${next ? ` (next check: ${next})` : ""}.`, after: `<div class="hero-actions"><button class="btn" id="newW" type="button">${icon("plus")} New watchlist</button></div>` })}
    <section class="card" aria-labelledby="h-wl"><h2 id="h-wl">Your watchlists</h2>
      ${wls.length ? wls.map((w) => `<div class="case-item"><div><b>${esc(w.name)}</b> ${w.active ? "" : `<span class="pill neutral">${icon("pause")}Paused</span>`}
        <div class="chips">${[...w.industries, ...w.keywords].map((x) => `<span class="chip">${esc(x)}</span>`).join("")}</div>
        <div class="small muted">Only ideas scoring ${w.min_score} or more · last checked ${w.last_scan ? when(w.last_scan) : "never"} · ${w.new_events} new</div></div>
        <div class="toolbar"><button class="btn small" data-scan="${esc(w.id)}" type="button">${icon("refresh")} Check now</button><button class="btn ghost small" data-edit="${esc(w.id)}" type="button">${icon("edit")} Edit</button></div></div>`).join("")
        : `<div class="empty">${icon("lightbulb")}<h3>No watchlists yet</h3><p>A watchlist tells Casewright which industries and topics you teach. Create one and new case ideas will appear here.</p><button class="btn" id="newW2" type="button">Create a watchlist</button></div>`}
    </section>
    <section class="card" aria-labelledby="evTitle"><div class="case-head"><h2 id="evTitle">New case ideas</h2>
      <div class="segmented" role="group" aria-label="Show ideas"><button type="button" id="showNew" aria-pressed="true">New</button><button type="button" id="showDis" aria-pressed="false">Dismissed</button></div></div>
      ${aiNotice()}<p class="small muted" id="evCount" role="status"></p><div id="events"></div></section>`;
  drawEvents(events);
  $("#newW").onclick = () => watchDialog();
  if ($("#newW2")) $("#newW2").onclick = () => watchDialog();
  $$("[data-edit]").forEach((b) => (b.onclick = () => watchDialog(wls.find((w) => w.id === b.dataset.edit))));
  $$("[data-scan]").forEach((b) => (b.onclick = async () => {
    busy(b, true, "Checking news…");
    try { const r = await api(`/api/watchlists/${b.dataset.scan}/scan`, { method: "POST" }); toast(r.flagged ? `Found ${r.flagged} new idea${r.flagged === 1 ? "" : "s"}.` : "No new ideas right now. We'll keep checking."); viewMonitor(); }
    catch (e) { toast(e.message, true); busy(b, false); }
  }));
  const show = async (dismissed) => {
    $("#showNew").setAttribute("aria-pressed", String(!dismissed)); $("#showDis").setAttribute("aria-pressed", String(dismissed));
    $("#evTitle").textContent = dismissed ? "Dismissed ideas" : "New case ideas";
    drawEvents(await api("/api/events?status=" + (dismissed ? "dismissed" : "new")), dismissed);
  };
  $("#showNew").onclick = () => show(false);
  $("#showDis").onclick = () => show(true);
}

function drawEvents(events, dismissed = false) {
  $("#evCount").textContent = events.length ? `${events.length} idea${events.length === 1 ? "" : "s"}, best fit first.` : "";
  $("#events").innerHTML = events.length ? [...events].sort((a, b) => (b.score || 0) - (a.score || 0)).map((e) => `<article class="event">
      <div class="score ${e.score >= 75 ? "hi" : ""}" aria-hidden="true">${esc(e.score)}</div>
      <div><h3>${safeUrl(e.url) ? `<a href="${esc(e.url)}" target="_blank" rel="noopener noreferrer">${esc(e.title)}<span class="sr-only"> (opens in a new tab)</span></a>` : esc(e.title)}</h3>
        ${meter("Fit", e.score, "how well this event would work as a case")}
        <div class="small muted">${esc(e.source || "")} ${e.published ? "· " + esc(e.published) : ""} · ${esc(e.watchlist || "")}</div>
        <p><b>Possible dilemma:</b> ${esc(e.dilemma)}</p><p class="small muted">${esc(e.rationale)}</p></div>
      <div class="acts"><button class="btn small" data-draft="${esc(e.id)}" type="button">Write this case</button>${dismissed ? "" : `<button class="btn ghost small" data-dis="${esc(e.id)}" type="button">Not interested</button>`}</div></article>`).join("")
    : `<div class="empty">${icon("lightbulb")}<h3>${dismissed ? "Nothing dismissed" : "No new ideas yet"}</h3><p>${dismissed ? "Ideas you mark as not interesting are listed here." : "Press <b>Check now</b> on a watchlist, or wait for the next automatic check."}</p></div>`;
  $$("[data-dis]").forEach((b) => (b.onclick = async () => {
    busy(b, true, "Dismissing…");
    try { await api(`/api/events/${b.dataset.dis}/dismiss`, { method: "POST" }); b.closest(".event").remove(); toast("Idea dismissed. Find it under Dismissed."); }
    catch (e) { toast(e.message, true); busy(b, false); }
  }));
  $$("[data-draft]").forEach((b) => (b.onclick = () => draftEvent(b)));
}

function watchDialog(w) {
  const v = w || { name: "", industries: [], keywords: [], regions: [], feeds: [], min_score: 60, active: true };
  modal(`<h2 id="wTitle">${w ? "Edit" : "New"} watchlist</h2>
    <div id="werr" class="callout danger" role="alert" tabindex="-1" hidden></div>
    <div class="field"><label for="wn">Name</label><input type="text" id="wn" value="${esc(v.name)}" placeholder="e.g. Indian retail and consumer brands" aria-describedby="wn-err">${errSlot("wn")}</div>
    <div class="field"><label for="wi">Industries <span class="hint">(separate with commas)</span></label><input type="text" id="wi" value="${esc(v.industries.join(", "))}" placeholder="Retail, FMCG, Fintech" aria-describedby="wi-hint wi-err"><div class="hint" id="wi-hint">Add at least one industry or one keyword.</div>${errSlot("wi")}</div>
    <div class="field"><label for="wk">Keywords or company names <span class="hint">(separate with commas)</span></label><input type="text" id="wk" value="${esc(v.keywords.join(", "))}" placeholder="customer loyalty, acquisition, Tata, layoffs"></div>
    <div class="field"><label for="wr">Countries or regions <span class="hint">(optional)</span></label><input type="text" id="wr" value="${esc(v.regions.join(", "))}" placeholder="India"></div>
    <div class="field"><label for="ws">Only alert me for ideas scoring at least <b id="wsv" class="tnum">${v.min_score}</b> out of 100</label><input type="range" id="ws" min="30" max="90" step="5" value="${v.min_score}"></div>
    <details><summary>Advanced: extra news feeds (RSS)</summary><div class="field"><label for="wf" class="sr-only">RSS feed addresses</label><textarea id="wf" rows="3" placeholder="One RSS feed address per line" aria-describedby="wf-err">${esc(v.feeds.join("\n"))}</textarea>${errSlot("wf")}</div></details>
    <label class="check-row"><input type="checkbox" id="wa" ${v.active ? "checked" : ""}> Active: check the news automatically</label>
    <div class="actions"><button class="btn" id="wsave" type="button">Save watchlist</button><button class="btn ghost" data-close type="button">Cancel</button>${w ? `<button class="btn quiet danger" id="wdel" type="button">${icon("trash")} Delete…</button>` : ""}</div>`);
  $("#ws").oninput = () => ($("#wsv").textContent = $("#ws").value);
  const list = (id) => $(id).value.split(/[,\n]/).map((x) => x.trim()).filter(Boolean);
  $("#wsave").onclick = async () => {
    const problems = [];
    const check = (id, msg) => { setErr(id, msg); if (msg) problems.push(id); };
    check("wn", $("#wn").value.trim() ? "" : "Give the watchlist a name, so you can tell your lists apart.");
    check("wi", list("#wi").length || list("#wk").length ? "" : "Add at least one industry or keyword to watch.");
    check("wf", list("#wf").every((u) => /^https?:\/\/\S+$/i.test(u)) ? "" : "Each feed address must start with http:// or https://, one per line.");
    if (problems.length) { $("#" + problems[0])?.focus?.(); return; }
    const body = { name: $("#wn").value.trim(), industries: list("#wi"), keywords: list("#wk"), regions: list("#wr"), feeds: list("#wf"), min_score: +$("#ws").value, active: $("#wa").checked };
    const b = $("#wsave"); busy(b, true, "Saving…");
    try {
      if (w) await api("/api/watchlists/" + w.id, { method: "PUT", json: body });
      else await api("/api/watchlists", { method: "POST", json: body });
      state.watchCount = null;
      closeModal(); toast(w ? "Watchlist updated." : "Watchlist created. Press Check now to see ideas straight away."); viewMonitor();
    } catch (e) { busy(b, false); const box = $("#werr"); box.hidden = false; box.textContent = e.message; box.focus?.(); }
  };
  if (w) $("#wdel").onclick = async () => {
    if (!(await ask(`"${w.name}" will stop checking the news. Ideas already found stay in your list.`, { title: "Delete this watchlist?", confirmLabel: "Delete watchlist" }))) return;
    await api("/api/watchlists/" + w.id, { method: "DELETE" }); state.watchCount = null; closeModal(); toast("Watchlist deleted."); viewMonitor();
  };
}
