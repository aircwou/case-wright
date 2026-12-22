"use strict";

/* ------------------------------------------------------------------ inbox & settings */
async function viewInbox() {
  const ns = await api("/api/notifications");
  const unread = ns.filter((n) => !n.read).length;
  app.innerHTML = `${hero("Inbox", { sub: unread ? `${unread} unread` : "You're all caught up.", after: unread ? `<div class="hero-actions"><button class="btn ghost" id="markAll" type="button">${icon("check")} Mark all as read</button></div>` : "" })}
    <div class="card">${ns.length ? `<ul class="inbox-list">${ns.map((n) => `<li class="inbox-item${n.read ? "" : " unread"}"><div>
      <div class="inbox-subject"><b>${esc(n.subject)}</b>${n.read ? "" : ` <span class="pill info">New</span>`}</div>
      <div class="small muted">${when(n.created_at)}${n.emailed ? " · also emailed" : ""}</div>
      <p class="small inbox-body">${esc(n.body.slice(0, 600))}</p></div>${String(n.link || "").startsWith("#/") || safeUrl(n.link) ? `<a class="btn ghost small" href="${esc(n.link)}">Open</a>` : ""}</li>`).join("")}</ul>`
      : `<div class="empty">${icon("bell")}<h3>No messages yet</h3><p>You'll get a message here when a case is ready or new case ideas are found.</p></div>`}</div>`;
  if ($("#markAll")) $("#markAll").onclick = async () => { await api("/api/notifications/read", { method: "POST" }); updateUnread(); viewInbox(); };
  else if (ns.length) { await api("/api/notifications/read", { method: "POST" }); updateUnread(); }
}

// A short confirmation next to the button that was pressed; screen readers hear it too.
function saved(id, msg) { const el = $("#" + id); if (el) el.innerHTML = `${icon("check-circle")} ${esc(msg)}`; toast(msg); }

function viewSettings() {
  const m = state.me, forced = !!m.must_change_password;
  const theme = window.getTheme ? window.getTheme() : "system";
  const THEMES = [["light", "sun", "Light"], ["dark", "moon", "Dark"], ["system", "monitor", "System"]];
  const sections = forced ? "" : `
    <section class="card narrow" aria-labelledby="s-profile"><h2 id="s-profile">Profile</h2>
      <form id="pf" novalidate>
        <div class="field"><label for="sn">Name</label><input type="text" id="sn" maxlength="120" value="${esc(m.name)}" autocomplete="name" aria-describedby="sn-err">${errSlot("sn")}</div>
        <div class="field"><label for="si">Institution <span class="hint">(optional)</span></label><input type="text" id="si" maxlength="200" value="${esc(m.institution)}" autocomplete="organization"></div>
        <div class="field"><label for="sm">Email</label><input type="email" id="sm" value="${esc(m.email)}" disabled aria-describedby="sm-hint"><div class="hint" id="sm-hint">Your email is how you sign in. Ask your administrator if it needs to change.</div></div>
        <div class="actions"><button class="btn">Save profile</button><span class="save-ok" id="pf-ok" role="status"></span></div></form></section>
    <section class="card narrow" aria-labelledby="s-look"><h2 id="s-look">Appearance</h2>
      <fieldset class="plain"><legend class="sr-only">Colour theme</legend>
        <div class="segmented">${THEMES.map(([k, ic, l]) => `<label><input type="radio" name="theme" value="${k}" ${theme === k ? "checked" : ""}>${icon(ic)} ${l}</label>`).join("")}</div></fieldset>
      <p class="small muted">Applies straight away on this device.</p><p class="save-ok" id="look-ok" role="status"></p></section>
    <section class="card narrow" aria-labelledby="s-mail"><h2 id="s-mail">Notifications</h2>
      <form id="nf"><label class="check-row"><input type="checkbox" class="switch" id="se" role="switch" ${m.email_alerts ? "checked" : ""}> Email me when a case is ready or new case ideas are found</label>
        ${state.status.email ? "" : `<p class="small muted">Email isn't set up on this server yet, so messages only appear in your Inbox.</p>`}
        <div class="actions"><button class="btn">Save notifications</button><span class="save-ok" id="nf-ok" role="status"></span></div></form></section>`;
  const dataCard = forced ? "" : `
    <section class="card narrow" aria-labelledby="s-data"><h2 id="s-data">Data and privacy</h2>
      <p>Your cases, the sources you add and your messages are stored on this server. Material you send for writing is processed by the AI services listed in the privacy notice.</p>
      <div class="actions"><a class="btn ghost" href="#/privacy">Read the privacy notice</a>
        <a class="btn ghost" href="/api/me/export" download="casewright-my-data.json">${icon("download")} Download my data</a></div>
      <p class="small muted">A file with your profile, your cases (including the text they were made from) and their learning materials.</p></section>
    ${m.role === "admin" ? "" : `<section class="card narrow" aria-labelledby="s-del"><h2 id="s-del">Delete my account</h2>
      <p>This permanently deletes your account and everything in it: your cases, class games, quizzes, messages and settings. Links you shared with students stop working. It can't be undone, so download your data first if you want a copy.</p>
      <form id="delf" novalidate><div class="callout danger" id="dele" role="alert" tabindex="-1" hidden></div>${errSummary()}
      ${pwField("dp", "Your password")}
      <div class="actions"><button class="btn danger" id="delb">Delete my account and all my data</button></div></form></section>`}
    ${m.role === "admin" ? `<section class="card narrow" aria-labelledby="s-admin"><h2 id="s-admin">Administration</h2><p class="muted">AI providers, users, invitations and limits. You will be asked to sign in again with a two-factor code.</p><a class="btn ghost" href="/admin">Open the admin panel</a></section>` : ""}`;
  app.innerHTML = `${hero(forced ? "Choose a new password" : "Settings")}${sections}
    <section class="card narrow" aria-labelledby="s-pw"><h2 id="s-pw">${forced ? "Choose your own password" : "Password"}</h2>
    ${forced ? `<p>You signed in with a temporary password. Choose your own password to continue.</p>` : `<p class="muted">Changing it signs you out on your other devices.</p>`}
    <form id="pwf" novalidate><div class="callout danger" id="pwe" role="alert" tabindex="-1" hidden></div>${errSummary()}
    ${pwField("pc", forced ? "Temporary password" : "Current password")}
    ${pwField("pn", "New password", { auto: "new-password", hint: "(at least 8 characters, not a common one)", min: 8 })}
    ${pwField("pr", "New password again", { auto: "new-password", min: 8 })}
    <div class="actions"><button class="btn" id="psave">${forced ? "Save password and continue" : "Change password"}</button><span class="save-ok" id="pw-ok" role="status"></span></div></form></section>
    ${dataCard}`;
  const refreshMe = async () => { state.me = await api("/api/me"); window.Shell?.update({ hash: location.hash, me: state.me, bare: false, locked: !!state.me.must_change_password }); };
  if (!forced) {
    $("#pf").onsubmit = async (e) => {
      e.preventDefault();
      if (!validateForm([["sn", (v) => (v ? "" : "Enter your name.")]], "none")) return;
      const b = $("#pf button.btn"); busy(b, true, "Saving…");
      try { await api("/api/me", { method: "PATCH", json: { name: $("#sn").value.trim(), institution: $("#si").value, email_alerts: !!state.me.email_alerts } }); await refreshMe(); saved("pf-ok", "Profile saved."); }
      catch (err) { toast(err.message, true); }
      busy(b, false);
    };
    $("#nf").onsubmit = async (e) => {
      e.preventDefault();
      const b = $("#nf button.btn"); busy(b, true, "Saving…");
      try { await api("/api/me", { method: "PATCH", json: { name: state.me.name, institution: state.me.institution || "", email_alerts: $("#se").checked } }); await refreshMe(); saved("nf-ok", "Notification choice saved."); }
      catch (err) { toast(err.message, true); }
      busy(b, false);
    };
    $$("input[name=theme]").forEach((r) => (r.onchange = () => { window.setTheme?.(r.value); window.Shell?.markTheme?.(); saved("look-ok", `Appearance set to ${THEMES.find((t) => t[0] === r.value)[2].toLowerCase()}.`); }));
  }
  if (!forced && $("#delf")) $("#delf").onsubmit = async (e) => {
    e.preventDefault(); formError("", "dele");
    if (!validateForm([["dp", (v) => (v ? "" : "Enter your password to confirm.")]])) return;
    if (!confirm("Delete your account and all your data for good? This can't be undone.")) return;
    const b = $("#delb"); busy(b, true, "Deleting…");
    try {
      await api("/api/me/delete", { method: "POST", json: { password: $("#dp").value } });
      state.me = null; state.wizard = null; location.hash = "#/login"; setTimeout(() => toast("Your account and data were deleted."), 300);
    } catch (err) { formError(err.message, "dele"); busy(b, false); }
  };
  $("#pwf").onsubmit = async (e) => {
    e.preventDefault(); formError("", "pwe");
    if (!validateForm([["pc", (v) => (v ? "" : forced ? "Enter the temporary password you were given." : "Enter your current password.")],
      ["pn", (v) => (v.length < 8 ? "Choose a password of at least 8 characters." : "")], ["pr", (v) => (v !== $("#pn").value.trim() ? "The two new passwords don't match. Type the same password again." : "")]])) return;
    const b = $("#psave"); busy(b, true, "Saving…");
    try {
      await api("/api/auth/password", { method: "POST", json: { current_password: $("#pc").value, new_password: $("#pn").value } });
      await refreshMe();
      if (forced) { toast("Password changed."); location.hash = "#/"; } else { $("#pwf").reset(); busy(b, false); saved("pw-ok", "Password changed."); }
    } catch (err) { formError(err.message, "pwe"); busy(b, false); }
  };
}

/* ------------------------------------------------------------------ privacy */
function viewPrivacy() {
  const names = state.status.providers || [];
  app.innerHTML = `<article class="privacy${state.me ? "" : " panel-wrap landing"}">${window.PRIVACY || ""}
    <h2>AI services in use now</h2><p>${state.status.demo_mode ? "None: the site is in demo mode." : names.length ? names.map(esc).join(", ") : "None set up yet."}</p>
    <p><a href="#/">Back to Casewright</a></p></article>`;
}

/* ------------------------------------------------------------------ help */
// Searchable: typing narrows the section list to the sections that contain every word, and shows where they appear.
// Without a search the page shows one section at a time, as before.
const helpText = (h) => (h.text ||= String(h.html).replace(/<[^>]+>/g, " ").replace(/&(?:[a-z]+|#\d+);/gi, " ").replace(/\s+/g, " ").trim());
function helpSnippet(text, terms) {
  const low = text.toLowerCase(), at = Math.min(...terms.map((t) => { const i = low.indexOf(t); return i < 0 ? Infinity : i; }));
  const from = Math.max(0, (at === Infinity ? 0 : at) - 60), piece = text.slice(from, from + 200);
  const re = new RegExp("(" + terms.map((t) => t.replace(/[.*+?^${}()|[\]\\]/g, "\\$&")).join("|") + ")", "gi");
  return (from ? "…" : "") + piece.split(re).map((x, i) => (i % 2 ? `<mark>${esc(x)}</mark>` : esc(x))).join("") + (from + 200 < text.length ? "…" : "");
}

function viewHelp(section) {
  const H = window.HELP || [];
  const cur = H.find((h) => h.id === section) || H[0];
  state.helpQ = state.helpQ || "";
  app.innerHTML = `${hero("Help and guide", { sub: "Short guides for each part of Casewright." })}<div class="help">
    <aside class="help-nav">
      <div class="help-search"><label class="sr-only" for="helpQ">Search the help</label>${icon("search")}<input type="search" id="helpQ" placeholder="Search the help" autocomplete="off" value="${esc(state.helpQ)}"></div>
      <label class="sr-only" for="helpSel">Go to a section</label>
      <select id="helpSel" class="help-sel">${H.map((h) => `<option value="${h.id}" ${h.id === cur.id ? "selected" : ""}>${esc(h.title)}</option>`).join("")}</select>
      <nav id="helpNav" aria-label="Help sections"></nav>
    </aside>
    <div class="help-main"><p class="sr-only" id="helpCount" role="status" aria-live="polite"></p><div id="helpResults" hidden></div>
      <article class="card help-article" id="helpArticle">${cur.html}</article></div></div>`;
  const nav = $("#helpNav"), terms = () => state.helpQ.toLowerCase().split(/\s+/).filter(Boolean);
  const draw = () => {
    const t = terms();
    const hits = t.length ? H.filter((h) => t.every((w) => (h.title + " " + helpText(h)).toLowerCase().includes(w))) : H;
    nav.innerHTML = hits.map((h) => `<a href="#/help/${h.id}" ${!t.length && h.id === cur.id ? `aria-current="page"` : ""}>${esc(h.title)}</a>`).join("") || `<p class="muted small">No section matches.</p>`;
    $("#helpArticle").hidden = !!t.length; $("#helpResults").hidden = !t.length;
    $("#helpCount").textContent = t.length ? `${hits.length} ${hits.length === 1 ? "section matches" : "sections match"}` : "";
    $("#helpResults").innerHTML = t.length ? (hits.length ? hits.map((h) => `<a class="card help-hit" href="#/help/${h.id}"><b>${esc(h.title)}</b><span>${helpSnippet(helpText(h), t)}</span></a>`).join("")
      : `<div class="empty">${icon("search")}<h3>Nothing found for "${esc(state.helpQ)}"</h3><p>Try fewer or different words, such as "share", "arena" or "password".</p></div>`) : "";
    $$("#helpResults a, #helpNav a").forEach((a) => (a.onclick = () => { state.helpQ = ""; })); // opening a result shows that section, not the list again
  };
  $("#helpQ").oninput = (e) => { state.helpQ = e.target.value; draw(); };
  $("#helpSel").onchange = (e) => { state.helpQ = ""; location.hash = "#/help/" + e.target.value; };
  draw();
}
