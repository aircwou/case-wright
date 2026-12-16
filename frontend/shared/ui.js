/* Casewright UI helpers (window.UI). Plain script, no inline handlers, CSP safe. Every helper returns an HTML string
   except confirm() and announce(). Text arguments are escaped here; arguments documented as "html" are trusted markup
   that the caller has already escaped. */
(() => {
  const SPRITE = "/static/shared/icons.svg";
  const esc = (s) => String(s ?? "").replace(/[&<>"']/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c]));
  const cls = (...a) => a.filter(Boolean).join(" ");

  // Extra attributes: {id: "x", "data-a": 1}. Names are checked and on* handlers refused, values escaped.
  const attrs = (o) => Object.entries(o || {}).filter(([k, v]) => /^[a-z][\w:-]*$/i.test(k) && !/^on/i.test(k) && v !== false && v != null)
    .map(([k, v]) => (v === true ? ` ${k}` : ` ${k}="${esc(v)}"`)).join("");

  /* UI.icon("home", { label: "Home", solid: true, size: "sm"|"lg", className: "x" }) */
  function icon(name, o = {}) {
    const c = cls("icon", o.solid && "solid", o.size, o.className);
    const a = o.label ? ` role="img" aria-label="${esc(o.label)}"` : ` aria-hidden="true" focusable="false"`;
    return `<svg class="${esc(c)}"${a}><use href="${SPRITE}#i-${esc(name)}"/></svg>`;
  }

  /* UI.button({ text, variant: "ghost"|"quiet"|"danger"|"ok", small, block, icon, iconOnly, label, href, busy, disabled, type, id, attrs })
     iconOnly buttons need `label` (the accessible name). `text` is escaped; use `html` for trusted markup. */
  function button(o = {}) {
    const c = cls("btn", o.variant, o.small && "small", o.block && "block", o.iconOnly && "icon-only", o.className);
    const inner = (o.icon ? icon(o.icon) : "") + (o.iconOnly ? "" : (o.html != null ? o.html : esc(o.text)));
    const common = ` class="${esc(c)}"${o.id ? ` id="${esc(o.id)}"` : ""}${o.label ? ` aria-label="${esc(o.label)}"` : ""}${o.busy ? ` aria-busy="true"` : ""}${attrs(o.attrs)}`;
    if (o.href) return `<a${common} href="${esc(o.href)}"${o.disabled ? ` aria-disabled="true"` : ""}>${inner}</a>`;
    return `<button type="${esc(o.type || "button")}"${common}${o.disabled ? " disabled" : ""}>${inner}</button>`;
  }

  /* UI.badge("ready", "Ready") -> status pill with icon + text. Statuses: ready, running, queued, failed, warning, info, draft, neutral. */
  const STATUS_ICON = { ready: "check-circle", success: "check-circle", running: "refresh", queued: "clock", failed: "alert-circle", danger: "alert-circle", error: "alert-circle", warning: "alert-triangle", warn: "alert-triangle", info: "info", draft: "file-text" };
  function badge(status, text, o = {}) {
    const s = String(status || "neutral");
    const ic = o.icon === false ? "" : icon(o.icon || STATUS_ICON[s] || "info", { size: "sm" });
    return `<span class="status${o.className ? " " + esc(o.className) : ""}" data-status="${esc(s)}">${ic}<span>${esc(text)}</span></span>`;
  }

  /* UI.callout("info"|"warn"|"danger"|"success", html, { title }) */
  const CALLOUT_ICON = { info: "info", warn: "alert-triangle", danger: "alert-circle", success: "check-circle" };
  function callout(kind, html, o = {}) {
    const k = CALLOUT_ICON[kind] ? kind : "info";
    const role = k === "danger" ? ` role="alert"` : "";
    return `<div class="callout ${k}"${role}>${icon(CALLOUT_ICON[k])}<div>${o.title ? `<strong>${esc(o.title)}</strong> ` : ""}${html || ""}</div></div>`;
  }

  /* UI.empty({ icon, title, text, action }) action is html (for example UI.button({...})). */
  function empty(o = {}) {
    return `<div class="empty">${o.icon ? icon(o.icon) : ""}${o.title ? `<h3>${esc(o.title)}</h3>` : ""}${o.text ? `<p>${esc(o.text)}</p>` : ""}${o.action || ""}</div>`;
  }

  /* UI.skeleton(3) -> three placeholder lines; screen readers get "Loading". */
  function skeleton(lines = 3) {
    const n = Math.max(1, Math.min(12, Number(lines) || 3));
    return `<div aria-busy="true"><span class="sr-only" role="status">Loading</span>${Array.from({ length: n }, (_, i) => `<span class="skeleton${i === n - 1 && n > 1 ? " short" : ""}" aria-hidden="true"></span>`).join("")}</div>`;
  }

  /* UI.announce("Case saved"): polite live region, created once. */
  let live;
  function announce(msg) {
    if (typeof document === "undefined") return;
    if (!live || !live.isConnected) {
      live = document.createElement("div");
      live.id = "uiLive"; live.className = "sr-only";
      live.setAttribute("role", "status"); live.setAttribute("aria-live", "polite"); live.setAttribute("aria-atomic", "true");
      document.body.appendChild(live);
    }
    live.textContent = "";
    setTimeout(() => { live.textContent = String(msg ?? ""); }, 60); // a changed node is announced even when the text repeats
  }

  /* UI.confirm({ title, body, bodyHtml, confirmLabel, cancelLabel, danger }) -> Promise<boolean>
     Native <dialog>: focus is trapped, ESC or Cancel resolve false, and focus returns to what had it before.
     A destructive dialog puts initial focus on Cancel. */
  let seq = 0;
  function confirm(o = {}) {
    return new Promise((resolve) => {
      const id = `cf${++seq}`;
      const from = document.activeElement;
      const d = document.createElement("dialog");
      d.className = "modal-card dlg";
      d.setAttribute("aria-labelledby", `${id}t`);
      if (o.body || o.bodyHtml) d.setAttribute("aria-describedby", `${id}b`);
      d.innerHTML = `<h2 id="${id}t">${esc(o.title || "Are you sure?")}</h2>
        ${o.body || o.bodyHtml ? `<div id="${id}b">${o.bodyHtml != null ? o.bodyHtml : `<p>${esc(o.body)}</p>`}</div>` : ""}
        <div class="actions">
          <button type="button" class="btn ghost" data-r="0">${esc(o.cancelLabel || "Cancel")}</button>
          <button type="button" class="btn${o.danger ? " danger" : ""}" data-r="1">${esc(o.confirmLabel || "Confirm")}</button>
        </div>`;
      let result = false;
      d.addEventListener("click", (e) => {
        const b = e.target.closest?.("[data-r]");
        if (b) { result = b.dataset.r === "1"; d.close(); }
        else if (e.target === d) { // a click outside the card (on the backdrop) cancels; padding inside the card does not
          const r = d.getBoundingClientRect();
          if (e.clientX < r.left || e.clientX > r.right || e.clientY < r.top || e.clientY > r.bottom) d.close();
        }
      });
      d.addEventListener("close", () => {
        d.remove();
        if (from && from.isConnected && from.focus) from.focus();
        resolve(result);
      });
      document.body.appendChild(d);
      if (d.showModal) d.showModal(); else d.setAttribute("open", "");
      (d.querySelector(o.danger ? '[data-r="0"]' : '[data-r="1"]') || d).focus();
    });
  }

  window.UI = { esc, icon, button, badge, callout, empty, skeleton, announce, confirm, SHAPES: ["circle", "square", "triangle", "diamond", "hexagon", "pentagon"] };
})();
