/* Runs in <head> before first paint so the chosen theme never flashes. "light" and "dark" are explicit; no stored value means follow the system. */
(() => {
  try {
    const t = localStorage.getItem("cw-theme");
    if (t === "light" || t === "dark") document.documentElement.dataset.theme = t;
  } catch (e) { /* storage blocked: follow the system */ }
  // Used by Settings > Appearance: window.setTheme("light" | "dark" | "system")
  window.setTheme = (t) => {
    try { t === "system" ? localStorage.removeItem("cw-theme") : localStorage.setItem("cw-theme", t); } catch (e) { /* ignore */ }
    if (t === "light" || t === "dark") document.documentElement.dataset.theme = t; else delete document.documentElement.dataset.theme;
  };
  window.getTheme = () => { try { return localStorage.getItem("cw-theme") || "system"; } catch (e) { return "system"; } };
})();
