/* Living style guide: every component in every state, in light, dark or system. Route: #/styleguide (not linked from the UI). */
(() => {
  const ICONS = ["home", "plus", "file-text", "library", "book-open", "layers", "trophy", "users", "user", "lightbulb", "bell", "help-circle", "settings", "shield", "log-out", "menu", "x",
    "chevron-right", "chevron-left", "chevron-down", "chevron-up", "arrow-left", "arrow-right", "arrow-up", "arrow-down", "arrow-up-down", "check", "check-circle", "alert-triangle", "alert-circle", "info",
    "search", "link", "upload", "mic", "send", "download", "printer", "share", "edit", "trash", "copy", "eye", "eye-off", "refresh", "clock", "play", "pause", "stop", "qr-code", "sun", "moon", "monitor",
    "more-horizontal", "filter", "external-link", "mail", "key", "lock", "sparkles", "newspaper", "globe", "bar-chart", "activity", "flag", "star", "circle", "square", "triangle", "diamond", "hexagon", "pentagon"];
  const SWATCHES = [["surface-0", "Canvas"], ["surface-1", "Card"], ["surface-2", "Inset"], ["border", "Border"], ["input-border", "Input border"], ["text", "Text"], ["text-muted", "Muted text"], ["text-subtle", "Subtle text"],
    ["brand", "Brand"], ["brand-strong", "Brand strong"], ["brand-soft", "Brand soft"], ["focus", "Focus"], ["success", "Success"], ["warning", "Warning"], ["info", "Info"], ["danger", "Danger"], ["live", "Live"],
    ["team-1", "Team 1"], ["team-2", "Team 2"], ["team-3", "Team 3"], ["team-4", "Team 4"], ["team-5", "Team 5"], ["team-6", "Team 6"]];

  const sec = (id, title, body, note = "") => `<section class="sg-sec" aria-labelledby="sg-${id}"><h2 id="sg-${id}">${title}</h2>${note ? `<p class="muted">${note}</p>` : ""}${body}</section>`;
  const demo = (label, html) => `<div class="sg-demo"><div class="sg-label">${label}</div>${html}</div>`;

  function view() {
    const UI = window.UI;
    const B = (o) => UI.button(o);
    const app = document.getElementById("app");
    document.title = "Style guide · Casewright";
    const topbar = document.getElementById("topbar"); if (topbar) topbar.hidden = true;
    const theme = window.getTheme ? window.getTheme() : "system";

    const colors = SWATCHES.map(([t, n]) => `<div class="sg-sw"><span class="sg-chip" style="background:var(--${t})"></span><span><b>${n}</b><br><code>--${t}</code></span></div>`).join("");
    const icons = ICONS.map((n) => `<div class="sg-ic">${UI.icon(n, { size: "lg" })}<code>${n}</code></div>`).join("");
    const shapes = UI.SHAPES.map((s, i) => `<span class="chip" style="color:var(--team-${i + 1})">${UI.icon(s, { solid: true })}<span style="color:var(--text)">Team ${i + 1} ${s}</span></span>`).join("");

    const buttons = `<div class="sg-grid">
      ${demo("Primary", `<div class="cluster">${B({ text: "Create case" })}${B({ text: "With icon", icon: "plus" })}${B({ text: "Disabled", disabled: true })}${B({ text: "Loading", busy: true })}</div>`)}
      ${demo("Secondary (.ghost)", `<div class="cluster">${B({ text: "Cancel", variant: "ghost" })}${B({ text: "Share", variant: "ghost", icon: "share" })}${B({ text: "Disabled", variant: "ghost", disabled: true })}${B({ text: "Loading", variant: "ghost", busy: true })}</div>`)}
      ${demo("Quiet (.quiet)", `<div class="cluster">${B({ text: "Skip", variant: "quiet" })}${B({ text: "Edit", variant: "quiet", icon: "edit" })}${B({ text: "Disabled", variant: "quiet", disabled: true })}</div>`)}
      ${demo("Danger (.danger, destroy only)", `<div class="cluster">${B({ text: "Delete case", variant: "danger", icon: "trash" })}${B({ text: "End game", variant: "ghost danger" })}${B({ text: "Remove", variant: "quiet danger" })}${B({ text: "Loading", variant: "danger", busy: true })}</div>`)}
      ${demo("Small, block, icon-only", `<div class="stack"><div class="cluster">${B({ text: "Small", small: true })}${B({ text: "Small ghost", small: true, variant: "ghost" })}${B({ label: "Search", icon: "search", iconOnly: true, variant: "ghost" })}${B({ label: "Close", icon: "x", iconOnly: true, variant: "quiet" })}${B({ label: "More", icon: "more-horizontal", iconOnly: true, small: true, variant: "ghost" })}</div>${B({ text: "Full width", block: true })}</div>`)}
      ${demo("Others", `<div class="cluster">${B({ text: "Done", variant: "ok", icon: "check" })}${B({ text: "Record", variant: "rec", icon: "mic" })}${B({ text: "Link style", href: "#/styleguide", variant: "ghost", icon: "external-link" })}<button type="button" class="linkbtn">Link button</button></div>`)}
    </div>`;

    const fields = `<div class="sg-grid">
      <div class="card"><div class="field"><label for="sg1">Case title</label><input id="sg1" type="text" placeholder="For example: Zomato's quick-commerce bet"><span class="hint">Shown to students at the top of the case.</span></div>
        <div class="field"><label for="sg2">Industry <span class="hint">(optional)</span></label><select id="sg2"><option>Retail</option><option>Energy</option><option>Healthcare</option></select></div>
        <div class="field"><label for="sg3">Notes</label><textarea id="sg3" placeholder="Anything the AI should know"></textarea></div></div>
      <div class="card"><div class="field"><label for="sg4">Link</label><input id="sg4" type="url" value="not-a-link" aria-invalid="true" aria-describedby="sg4e"><div class="field-error" id="sg4e">${UI.icon("alert-circle")}<span>Enter a full web address that starts with https://</span></div></div>
        <div class="field"><label for="sg5">Disabled</label><input id="sg5" type="text" value="Cannot change" disabled></div>
        <div class="field"><label for="sg6">Password</label><input id="sg6" type="password" value="secret123" autocomplete="off"></div></div>
      <div class="card"><fieldset class="choose"><legend>Include</legend>
          <label class="check-row"><input type="checkbox" checked> Teaching note</label><label class="check-row"><input type="checkbox"> Flashcards</label>
          <label class="check-row"><input type="radio" name="sgr" checked> Short</label><label class="check-row"><input type="radio" name="sgr"> Long</label></fieldset>
        <label class="check-row"><input type="checkbox" role="switch" class="switch" checked> Email me when a case is ready</label>
        <div class="field"><label for="sg7">Round length: <output id="sgo">8</output> minutes</label><input id="sg7" type="range" min="2" max="20" value="8"></div></div>
      <div class="card"><input type="file" id="sgf" class="sr-only"><label class="drop" for="sgf">${UI.icon("upload", { size: "lg" })}<br><strong>Drop a file here</strong><br><span class="hint">PDF, Word or text, up to 10 MB</span></label>
        <div class="tiles" style="grid-template-columns:1fr 1fr"><button type="button" class="tile on" aria-pressed="true"><strong>${UI.icon("link")} A link</strong><span class="small">News or report</span></button><button type="button" class="tile" aria-pressed="false"><strong>${UI.icon("mic")} Speak</strong><span class="small">Say it aloud</span></button></div></div>
    </div>`;

    const status = `<div class="stack">
      <div class="cluster">${UI.badge("ready", "Ready")}${UI.badge("running", "Writing")}${UI.badge("queued", "Waiting")}${UI.badge("failed", "Needs a retry")}${UI.badge("warning", "Check sources")}${UI.badge("info", "Sample")}${UI.badge("draft", "Draft")}${UI.badge("neutral", "Archived", { icon: false })}</div>
      <div class="cluster"><span class="pill ready">pill.ready</span><span class="pill running">pill.running</span><span class="pill queued">pill.queued</span><span class="pill failed">pill.failed</span><span class="pill">pill</span><span>Unread <span class="badge">3</span></span>
        <span class="conn on">Connected</span><span class="conn off">Reconnecting</span><span class="status" data-status="info"><span class="live-dot"></span> Live</span></div>
      <div class="chips"><span class="chip">Retail</span><span class="chip sample">Sample</span><button type="button" class="chip" aria-pressed="true">${UI.icon("check", { size: "sm" })} Selected</button><button type="button" class="chip" aria-pressed="false">Not selected</button></div>
      <div class="cluster">${shapes}</div></div>`;

    const nav = `<div class="stack">
      <div class="tabs" role="tablist" aria-label="Case sections"><button role="tab" class="on" aria-selected="true">Case</button><button role="tab" aria-selected="false">Teaching note</button><button role="tab" aria-selected="false">Exhibits ${UI.badge("info", "3", { icon: false })}</button><button role="tab" aria-selected="false">Questions</button><button role="tab" aria-selected="false">Materials</button></div>
      <div><div class="segmented" role="group" aria-label="Theme"><button type="button" aria-pressed="true">${UI.icon("sun")} Light</button><button type="button" aria-pressed="false">${UI.icon("moon")} Dark</button><button type="button" aria-pressed="false">${UI.icon("monitor")} System</button></div></div>
      <ol class="steps"><li class="step done"><b>1</b> Source</li><li class="step on" aria-current="step"><b>2</b> Check details</li><li class="step"><b>3</b> Generate</li></ol>
      <ol class="crumbs"><li><a href="#/cases">My cases</a></li><li><a href="#/styleguide">Quick commerce</a></li><li><span aria-current="page">Run in Arena</span></li></ol></div>`;

    const progress = `<div class="grid-auto" style="--min:280px">
      <div class="card"><div class="progress" role="progressbar" aria-valuenow="62" aria-valuemin="0" aria-valuemax="100" aria-label="Case progress"><div style="width:62%"></div></div>
        <ul class="stage-list"><li class="done">Reading your source</li><li class="done">Checking the facts</li><li class="now">Writing the teaching note</li><li>Building exhibits</li></ul></div>
      <div class="card"><p>Indeterminate</p><div class="progress indeterminate" role="progressbar" aria-label="Working"><div></div></div><p style="margin-top:16px"><span class="spinner" aria-hidden="true"></span> Spinner, <span class="spinner dark" aria-hidden="true"></span> brand spinner, <span class="live-dot"></span> live dot</p></div></div>`;

    const table = `<div class="table-wrap" tabindex="0" role="region" aria-label="Sample table, scrolls sideways if it is wide"><table class="data"><caption>Exhibit 1: Quarterly revenue (INR crore)</caption><thead><tr><th scope="col">Quarter</th><th scope="col" class="num"><button type="button" class="sort" aria-label="Sort by revenue">Revenue ${UI.icon("arrow-up-down", { size: "sm" })}</button></th><th scope="col">Status</th></tr></thead>
      <tbody><tr><th scope="row">Q1</th><td class="num">1,204.5</td><td>${UI.badge("ready", "Verified")}</td></tr><tr><th scope="row">Q2</th><td class="num">1,498.0</td><td>${UI.badge("warning", "Estimate")}</td></tr><tr><th scope="row">Q3</th><td class="num">1,811.2</td><td>${UI.badge("failed", "Unsupported")}</td></tr></tbody></table></div>`;

    const feedback = `<div class="stack">
      ${UI.callout("info", "Cases take two to four minutes. You can leave this page; we will email you.", { title: "Good to know." })}
      ${UI.callout("success", "Case saved to My cases.")}
      ${UI.callout("warn", "Two numbers could not be matched to a source. Review them before sharing.")}
      ${UI.callout("danger", "We could not reach the news site. Check the link and try again.", { title: "Link failed." })}
      <div class="tip"><strong>Tip.</strong> Press the Space bar to flip a flashcard.</div>
      <div class="privacy-note">Your file is sent to the AI service only to write this case.</div></div>`;

    const small = `<div class="stack"><div class="cluster"><button class="btn ghost" data-tip="Opens the live quiz for this case">Start quiz</button><button class="btn ghost" data-tip="Shown on hover or keyboard focus" data-tip-below>Hint below</button></div>
      <div class="cluster"><span class="initials sm" aria-hidden="true">AK</span><span class="initials" aria-hidden="true">PR</span><span class="initials lg" aria-hidden="true" style="--av: var(--info-fg)">SM</span><span class="initials-row" role="img" aria-label="Three students"><span class="initials" style="--av: var(--success-fg)">AB</span><span class="initials">CD</span><span class="initials" style="--av: var(--info-fg)">EF</span></span></div></div>`;
    const lists = `<div class="grid-auto" style="--min:320px">
      <div class="card"><div class="case-item"><div><a href="#/styleguide">Quick commerce in India</a><div class="small muted">Retail · 4 pages</div></div>${UI.badge("ready", "Ready")}</div>
        <div class="case-item"><div><a href="#/styleguide">Green hydrogen pricing</a><div class="small muted">Energy · writing</div></div>${UI.badge("running", "Writing")}</div>
        <div class="case-item"><div><a href="#/styleguide">A very long case title that must wrap onto a second line on small screens without breaking the row</a></div>${UI.badge("failed", "Retry")}</div></div>
      <div class="card"><div class="event"><div class="score hi">82</div><div><h3>Airline merger talks</h3><p class="small muted">Why it works: clear trade-offs, public numbers.</p></div><div class="acts">${B({ text: "Create case", small: true })}${B({ text: "Dismiss", small: true, variant: "quiet" })}</div></div></div>
      ${UI.empty({ icon: "library", title: "No cases yet", text: "Create your first case from a link, a file or an idea.", action: B({ text: "Create a case", icon: "plus" }) })}
      <div class="card" aria-hidden="true">${UI.skeleton(4)}</div></div>
      <details><summary>Details and summary</summary><p>Collapsed content sits here.</p><details><summary>Nested</summary><p>Plainer.</p></details></details>`;

    const overlays = `<div class="cluster">${B({ text: "Confirm dialog", variant: "ghost", attrs: { "data-sg": "confirm" } })}${B({ text: "Destructive dialog", variant: "ghost danger", attrs: { "data-sg": "danger" } })}
      ${B({ text: "Toast", variant: "ghost", attrs: { "data-sg": "toast" } })}${B({ text: "Toast with Undo", variant: "ghost", attrs: { "data-sg": "undo" } })}${B({ text: "Error toast", variant: "ghost", attrs: { "data-sg": "err" } })}${B({ text: "Announce", variant: "ghost", attrs: { "data-sg": "announce" } })}</div><p class="small muted" id="sgres" role="status"></p>`;

    app.innerHTML = `<div class="sg">
      <header class="page-hero"><h1>Style guide</h1><p>Every Casewright component in every state. Switch the theme to check light and dark.</p>
        <div class="hero-actions"><div class="segmented" role="group" aria-label="Theme" id="sgTheme">${[["light", "sun", "Light"], ["dark", "moon", "Dark"], ["system", "monitor", "System"]].map(([v, i, l]) => `<button type="button" data-theme-set="${v}" aria-pressed="${theme === v}">${UI.icon(i)} ${l}</button>`).join("")}</div></div></header>
      ${sec("colour", "Colour", `<div class="sg-sws">${colors}</div>`, "Tokens only. Status colours always come with an icon or a word.")}
      ${sec("type", "Type", `<div class="card"><h1>Heading 1, 32 on desktop</h1><h2>Heading 2, 24</h2><h3>Heading 3, 20</h3><p>Body text is 16 on 24 in Poppins, with <a href="#/styleguide">a link</a>, <code>code</code> and <strong>bold</strong>. <span class="muted">Muted text.</span> <span class="small">Small text, 14.</span></p>
        <p style="font-family:var(--font-serif);font-size:var(--fs-read);line-height:var(--lh-read);max-width:var(--measure)">Case documents use Source Serif 4 at 18 on 1.7, in a column of about seventy characters, so a three-page case stays comfortable to read.</p></div>`)}
      ${sec("icons", "Icons", `<div class="sg-icons">${icons}</div>`, "24px grid, 1.75px stroke, currentColor. Use UI.icon(name) or the sprite directly.")}
      ${sec("buttons", "Buttons", buttons)}
      ${sec("fields", "Fields", fields)}
      ${sec("status", "Status, chips, badges", status)}
      ${sec("nav", "Tabs, segmented control, stepper, breadcrumb", nav)}
      ${sec("progress", "Progress and loading", progress)}
      ${sec("table", "Table", table)}
      ${sec("feedback", "Callouts and notes", feedback)}
      ${sec("small", "Tooltip and initials badge", small, "A tooltip repeats the control\u2019s own label; it is never the only place a meaning lives.")}
      ${sec("lists", "Lists, empty state, skeleton, details", lists)}
      ${sec("overlays", "Dialog, toast, live region", overlays)}
    </div>`;

    const $ = (s) => app.querySelector(s);
    const res = (t) => { $("#sgres").textContent = t; };
    if (view.click) app.removeEventListener("click", view.click);
    if (view.input) app.removeEventListener("input", view.input);
    view.click = async (e) => {
      const th = e.target.closest("[data-theme-set]");
      if (th) {
        window.setTheme?.(th.dataset.themeSet);
        app.querySelectorAll("#sgTheme button").forEach((b) => b.setAttribute("aria-pressed", String(b === th)));
        return;
      }
      const seg = e.target.closest(".segmented > button:not([data-theme-set])");
      if (seg) { seg.parentElement.querySelectorAll("button").forEach((b) => b.setAttribute("aria-pressed", String(b === seg))); return; }
      const tab = e.target.closest(".tabs [role=tab]");
      if (tab) { tab.parentElement.querySelectorAll("[role=tab]").forEach((b) => { const on = b === tab; b.classList.toggle("on", on); b.setAttribute("aria-selected", String(on)); }); return; }
      const tile = e.target.closest(".tile");
      if (tile) { tile.parentElement.querySelectorAll(".tile").forEach((b) => { b.classList.toggle("on", b === tile); b.setAttribute("aria-pressed", String(b === tile)); }); return; }
      const chip = e.target.closest("button.chip");
      if (chip) { chip.setAttribute("aria-pressed", String(chip.getAttribute("aria-pressed") !== "true")); return; }
      const a = e.target.closest("[data-sg]")?.dataset.sg;
      if (!a) return;
      const t = document.getElementById("toast");
      const show = (html, err) => { t.innerHTML = html; t.className = "show" + (err ? " err" : ""); clearTimeout(show.id); show.id = setTimeout(() => { t.className = ""; }, 5000); };
      if (a === "confirm") res((await UI.confirm({ title: "Share this case?", body: "Anyone with the link can read it. You can turn the link off at any time.", confirmLabel: "Create link" })) ? "Confirmed." : "Cancelled.");
      if (a === "danger") res((await UI.confirm({ title: "Delete this case?", body: "This removes the case and its study materials. This cannot be undone.", confirmLabel: "Delete case", danger: true })) ? "Deleted." : "Cancelled.");
      if (a === "toast") show("Case saved.");
      if (a === "err") show("We could not save. Check your connection and try again.", true);
      if (a === "undo") show(`<span>Idea dismissed.</span><button type="button" data-sg="undone">Undo</button>`);
      if (a === "undone") { t.className = ""; res("Undone."); }
      if (a === "announce") { UI.announce("Round 2 starts in one minute."); res("Announced to screen readers: Round 2 starts in one minute."); }
    };
    view.input = (e) => { if (e.target.id === "sg7") $("#sgo").textContent = e.target.value; };
    app.addEventListener("click", view.click);
    app.addEventListener("input", view.input);
  }
  window.Styleguide = { view };
})();
