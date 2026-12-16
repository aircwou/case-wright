/* Runs in <head> before first paint so the chosen theme never flashes. Light is the default; the visitor can
   choose "dark" or "system" (follow the operating system, which means no data-theme attribute). */
(() => {
  const apply = (t) => { if (t === "system") delete document.documentElement.dataset.theme; else document.documentElement.dataset.theme = t === "dark" ? "dark" : "light"; };
  window.getTheme = () => { try { return localStorage.getItem("cw-theme") || "light"; } catch (e) { return "light"; } };
  // Used by Settings > Appearance: window.setTheme("light" | "dark" | "system")
  window.setTheme = (t) => {
    try { localStorage.setItem("cw-theme", t); } catch (e) { /* storage blocked: the choice lasts for this page */ }
    apply(t);
  };
  apply(window.getTheme());
})();
