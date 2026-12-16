/* Presentation only: the app shell (sidebar, top bar, bell, account menu, bottom bar).
   app.js calls Shell.update() on every route change and Shell.setUnread() when the unread count changes.
   Everything here is plain DOM work so the router itself stays free of it.
   The administration page still carries its older markup: for it this file only keeps the phone menu button working. */
"use strict";

(() => {
  const $ = (s, root = document) => root.querySelector(s);
  const $$ = (s, root = document) => [...root.querySelectorAll(s)];
  const topbar = $("#topbar");
  if (!topbar) return;

  const bellBtn = $("#bellBtn");
  if (!bellBtn) {
    // Older markup (admin.html): a menu button that opens the navigation on phones.
    const nav = $("#nav"), menu = $("#menuBtn");
    if (nav && menu && menu.dataset.toggle) {
      menu.addEventListener("click", () => { nav.classList.toggle("open"); menu.setAttribute("aria-expanded", String(nav.classList.contains("open"))); });
      window.addEventListener("hashchange", () => nav.classList.remove("open"));
    }
    return;
  }

  const bottombar = $("#bottombar");
  const bellPop = $("#bellPop"), acctBtn = $("#acctBtn"), acctMenu = $("#acctMenu");
  const pairs = [[bellBtn, bellPop], [acctBtn, acctMenu]];
  let hooks = {};

  // Which navigation item a page belongs to.
  function keyFor(hash) {
    const h = hash || "#/";
    if (/^#\/?$/.test(h)) return "home";
    if (/^#\/new\b/.test(h)) return "new";
    if (/^#\/case\/\w+\/quiz/.test(h) || /^#\/quiz/.test(h)) return "quiz";
    if (/^#\/case\/\w+\/arena/.test(h) || /^#\/(arena|play)\b/.test(h)) return "arena";
    if (/^#\/cases?\b/.test(h)) return "cases";
    if (/^#\/materials\b/.test(h)) return "materials";
    if (/^#\/monitor\b/.test(h)) return "ideas";
    if (/^#\/help\b/.test(h)) return "help";
    if (/^#\/settings\b/.test(h)) return "settings";
    if (/^#\/inbox\b/.test(h)) return "inbox";
    return "";
  }

  function setOpen(btn, pop, open) {
    pop.hidden = !open;
    btn.setAttribute("aria-expanded", String(open));
  }
  function closeAll(except) {
    for (const [btn, pop] of pairs) if (pop !== except && !pop.hidden) setOpen(btn, pop, false);
  }
  for (const [btn, pop] of pairs) {
    btn.addEventListener("click", () => {
      const open = pop.hidden;
      closeAll(pop);
      setOpen(btn, pop, open);
      if (open && btn === bellBtn && hooks.onBell) hooks.onBell();
    });
    // Leaving the popover with the keyboard closes it, as does a click anywhere else.
    pop.parentElement.addEventListener("focusout", (e) => { if (!pop.hidden && e.relatedTarget && !pop.parentElement.contains(e.relatedTarget)) setOpen(btn, pop, false); });
    pop.addEventListener("click", (e) => { if (e.target.closest("a, #logout")) setOpen(btn, pop, false); });
  }
  document.addEventListener("click", (e) => { for (const [btn, pop] of pairs) if (!pop.hidden && !pop.parentElement.contains(e.target)) setOpen(btn, pop, false); });
  document.addEventListener("keydown", (e) => {
    if (e.key !== "Escape") return;
    for (const [btn, pop] of pairs) if (!pop.hidden) { setOpen(btn, pop, false); btn.focus(); }
  });
  window.addEventListener("hashchange", () => closeAll());

  // Appearance: Light, Dark or follow the system.
  function markTheme() {
    const t = window.getTheme ? window.getTheme() : "system";
    for (const b of $$("[data-theme-set]")) b.setAttribute("aria-pressed", String(b.dataset.themeSet === t));
  }
  for (const b of $$("[data-theme-set]")) b.addEventListener("click", () => { if (window.setTheme) window.setTheme(b.dataset.themeSet); markTheme(); document.dispatchEvent(new CustomEvent("cw-theme")); });
  markTheme();
  // The sidebar shows icons only on a small laptop: the name appears on hover.
  for (const a of $$(".nav-link")) a.title = a.textContent.trim();

  const initials = (name) => String(name || "?").split(/\s+/).filter((w) => w && !/^(prof|dr|mr|ms|mrs)\.?$/i.test(w)).slice(0, 2).map((w) => w[0].toUpperCase()).join("") || "?";

  function setUnread(n) {
    const count = Number(n) || 0;
    const badge = $("#unread");
    badge.hidden = !count;
    badge.textContent = count > 99 ? "99+" : String(count);
    bellBtn.setAttribute("aria-label", count ? `Inbox, ${count} unread` : "Inbox, no unread");
  }

  window.Shell = {
    keyFor,
    init(h) { hooks = h || {}; },
    setUnread,
    markTheme,
    // opts: { hash, me, bare, locked }
    update({ hash, me, bare, locked }) {
      const show = !!me && !bare;
      topbar.hidden = !show;
      topbar.classList.toggle("locked", !!locked);
      bottombar.hidden = !show || !!locked;
      document.body.classList.toggle("has-shell", show);
      document.body.classList.toggle("locked", show && !!locked);
      if (!show) { closeAll(); return; }
      const key = keyFor(hash);
      for (const a of $$("[data-nav]")) {
        if (a.dataset.nav === key) a.setAttribute("aria-current", "page"); else a.removeAttribute("aria-current");
      }
      if (key === "inbox") bellBtn.setAttribute("aria-current", "page"); else bellBtn.removeAttribute("aria-current");
      $("#username").textContent = me.name || "";
      $("#acctName").textContent = me.name || "";
      $("#acctEmail").textContent = me.email || "";
      $("#avatar").textContent = initials(me.name);
      $("#adminLink").hidden = me.role !== "admin";
      markTheme();
    },
  };
})();
