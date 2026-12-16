"use strict";

/* ------------------------------------------------------------------ router */
const VIEWS = { overview: viewOverview, providers: viewProviders, users: viewUsers, invitations: viewInvitations, settings: viewSettings, usage: viewUsage, audit: viewAudit };
const TITLES = { overview: "Overview", providers: "AI providers", users: "Users", invitations: "Invitations", settings: "Settings", usage: "Usage", audit: "Audit log" };
let renderCount = 0;
let shown = "";  // the section on screen, so a refresh after an action keeps the focus where it was

async function render() {
  if (!me) return;
  const section = Object.hasOwn(VIEWS, location.hash.slice(1)) ? location.hash.slice(1) : "overview";
  for (const a of document.querySelectorAll("#nav a")) {
    if (a.getAttribute("href") === "#" + section) a.setAttribute("aria-current", "page"); else a.removeAttribute("aria-current");
  }
  const mine = ++renderCount;
  let content;
  try { content = await VIEWS[section](); }
  catch (e) {
    if (e.silent) throw e;
    content = [pageHead(TITLES[section]), callout("danger", "This section could not be loaded", e.message, null), h("div", { class: "actions" }, button("Try again", render, "", "refresh"))];
  }
  if (mine !== renderCount || !me) return;
  const keepFocus = document.activeElement && app.contains && app.contains(document.activeElement);
  app.replaceChildren(...content.flat(Infinity).filter(Boolean));
  document.title = `${TITLES[section]} · Casewright administration`;
  if (section !== shown) {
    shown = section;
    const head = content.flat(Infinity).find((n) => n && n.heading);
    if (head) head.heading.focus({ preventScroll: true });
    if (window.scrollTo) window.scrollTo(0, 0);
    announce(TITLES[section] + " loaded.");
  } else if (keepFocus) app.focus({ preventScroll: true });  // the button that was pressed was replaced; do not drop focus on the page
}

async function start() {
  try {
    const r = await fetch("/api/admin/me", { credentials: "same-origin" });
    if (!r.ok) return showLogin();
    me = await r.json();
  } catch { return showLogin("The server could not be reached."); }
  $("topbar").hidden = false;
  $("who").textContent = me.email;
  $("session").textContent = `Session ends ${new Date(me.session_expires_at * 1000).toLocaleTimeString(undefined, { timeStyle: "short" })}`;
  await run(null, render);
}

window.addEventListener("hashchange", () => { setMenu(false); run(null, render); });
start();
