/* Presentation only: the phone navigation (bottom bar and menu drawer) used by both pages. */
"use strict";

(() => {
  const nav = document.getElementById("nav");
  const menu = document.getElementById("menuBtn");
  const links = [...document.querySelectorAll(".tabbar a")];

  // The bottom bar copies the current page and the unread mark from the main navigation.
  const sync = () => {
    for (const a of links) {
      const main = nav.querySelector(`a[href="${a.getAttribute("href")}"]`);
      a.classList.toggle("active", !!main?.classList.contains("active"));
      const badge = main?.querySelector(".badge");
      a.classList.toggle("alert", !!badge && !badge.hidden);
    }
    menu.setAttribute("aria-expanded", String(nav.classList.contains("open")));
  };
  new MutationObserver(sync).observe(nav, { subtree: true, childList: true, attributes: true, attributeFilter: ["class", "hidden"] });
  sync();

  // The main page opens and closes its menu in app.js; the admin page has no handler of its own.
  if (menu.dataset.toggle) {
    menu.addEventListener("click", () => nav.classList.toggle("open"));
    window.addEventListener("hashchange", () => nav.classList.remove("open"));
  }
})();
