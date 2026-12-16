/* Casewright administration page. No build step; no inline handlers (Content-Security-Policy).
   All server text is inserted as text nodes, never as HTML. */
"use strict";

const app = document.getElementById("app");
const dialog = document.getElementById("dialog");
const reauthDialog = document.getElementById("reauth");
const confirmBox = document.getElementById("confirm");
let me = null;

/* ------------------------------------------------------------------ helpers */
// append() and replaceChildren() turn an array into the text "[object …]", so flatten first.
const nodes = (list) => list.flat(Infinity).filter((c) => c !== null && c !== undefined && c !== false);
const $ = (id) => document.getElementById(id);

function h(tag, props, ...children) {
  const el = document.createElement(tag);
  for (const [k, v] of Object.entries(props || {})) {
    if (k.startsWith("on")) el.addEventListener(k.slice(2), v);
    else if (k === "class") el.className = v;
    else if (v === true) el.setAttribute(k, "");
    else if (v !== false && v !== null && v !== undefined) el.setAttribute(k, v);
  }
  el.append(...nodes(children));
  return el;
}

/* A sprite icon, or nothing where the page has no SVG support (and in the test harness). */
function icon(name) {
  if (!name || !document.createElementNS) return null;
  const NS = "http://www.w3.org/2000/svg";
  const svg = document.createElementNS(NS, "svg");
  svg.setAttribute("class", "icon");
  svg.setAttribute("aria-hidden", "true");
  const use = document.createElementNS(NS, "use");
  use.setAttribute("href", "/static/shared/icons.svg#i-" + name);
  svg.append(use);
  return svg;
}

const when = (t) => (t ? new Date(t * 1000).toLocaleString(undefined, { dateStyle: "medium", timeStyle: "short" }) : "never");
const whenLong = (t) => (t ? new Date(t * 1000).toLocaleString(undefined, { dateStyle: "medium", timeStyle: "medium" }) : "never");
const number = (n) => Number(n || 0).toLocaleString();
const pct = (a, b) => (b ? Math.round((100 * a) / b) : 0);

const BADGE_ICON = { ok: "check-circle", warn: "alert-triangle", bad: "alert-circle", info: "info", neutral: null };
/* A status is always an icon (where there is one) and a word, never a colour alone. */
const badge = (text, kind = "neutral", ic) => h("span", { class: "ad-badge " + kind }, icon(ic === undefined ? BADGE_ICON[kind] : ic), text);

const CALLOUT_ICON = { info: "info", warn: "alert-triangle", danger: "alert-circle", success: "check-circle" };
function callout(kind, title, body, link) {
  return h("div", { class: "callout ad-callout " + kind }, icon(CALLOUT_ICON[kind]),
    h("div", { class: "ad-callout-body" }, title ? h("strong", null, title) : null, body ? h("p", null, body) : null,
      link ? h("a", { href: link[0] }, link[1]) : null));
}

/* ------------------------------------------------------------------ feedback */
function announce(msg) {
  const live = $("live");
  live.textContent = "";
  setTimeout(() => { live.textContent = msg; }, 60);
}

function toast(msg, err = false, undo = null) {
  const t = $("toast");
  t.replaceChildren(...nodes([h("span", null, msg),
    undo ? h("button", { type: "button", class: "btn quiet small", onclick: () => { t.className = ""; run(null, undo); } }, "Undo") : null]));
  t.className = "show" + (err ? " err" : "");
  clearTimeout(t._timer);
  t._timer = setTimeout(() => (t.className = ""), err ? 7000 : undo ? 9000 : 4000);
}

/* Run an action from a button: disable it meanwhile and show any error. */
async function run(el, action) {
  if (el) { el.disabled = true; el.setAttribute("aria-busy", "true"); }
  try { await action(); }
  catch (e) { if (!e.silent) toast(e.message, true); }
  finally { if (el) { el.disabled = false; el.setAttribute("aria-busy", "false"); } }
}

class Silent extends Error { constructor() { super(""); this.silent = true; } }

const button = (label, onclick, cls = "ghost small", ic = null) =>
  h("button", { type: "button", class: "btn " + cls, onclick: (e) => run(e.currentTarget, onclick) }, icon(ic), label);

async function copyText(value, message = "Copied.") {
  try {
    await navigator.clipboard.writeText(value);
    toast(message);
    announce(message);
  } catch { toast("Couldn't copy. Select the text and copy it yourself.", true); }
}

/* ------------------------------------------------------------------ forms */
/* A labelled field: label, helper text, control, then an error line that is announced when it fills. */
function field(label, control, hint, extra) {
  const id = control.id;
  const err = h("p", { class: "ad-err", id: id + "-err", hidden: true });
  const help = hint ? h("p", { class: "ad-hint", id: id + "-hint" }, hint) : null;
  control.setAttribute("aria-describedby", [help ? id + "-hint" : "", id + "-err"].filter(Boolean).join(" "));
  const div = h("div", { class: "field" }, h("label", { for: id }, label), help, extra || control, err);
  div.errEl = err;
  div.control = control;
  return div;
}
const input = (id, props = {}) => h("input", { id, name: id, type: "text", ...props });
function setError(f, message) {
  f.errEl.textContent = message || "";
  f.errEl.hidden = !message;
  f.control.setAttribute("aria-invalid", message ? "true" : "false");
}

/* A password field with a show/hide button. Pasting is allowed, as password managers need. */
function passwordField(label, id, props = {}, hint) {
  const control = input(id, { type: "password", maxlength: 200, ...props });
  const toggle = h("button", { type: "button", class: "ad-eye", "aria-label": "Show " + label.toLowerCase(), "aria-pressed": "false",
    onclick: () => {
      const show = control.type === "password";
      control.type = show ? "text" : "password";
      toggle.setAttribute("aria-pressed", String(show));
      toggle.setAttribute("aria-label", (show ? "Hide " : "Show ") + label.toLowerCase());
      toggle.replaceChildren(...nodes([icon(show ? "eye-off" : "eye")]));
    } }, icon("eye"));
  return field(label, control, hint, h("div", { class: "ad-pw" }, control, toggle));
}

const checkbox = (id, label, checked) => {
  const box = h("input", { id, type: "checkbox" });
  box.checked = checked;
  return [h("label", { class: "inline", for: id }, box, label), box];
};

/* The list of problems shown after a failed submit; each one jumps to its field. */
function errorSummary() {
  const el = h("div", { class: "ad-summary", role: "alert", tabindex: "-1", hidden: true });
  el.show = (problems) => {
    el.hidden = problems.length === 0;
    el.replaceChildren(...nodes(problems.length ? [h("strong", null, problems.length === 1 ? "There is 1 problem" : `There are ${problems.length} problems`),
      h("ul", null, problems.map((p) => h("li", null, h("button", { type: "button", class: "ad-linkbtn", onclick: () => p.field.control.focus() }, p.message))))] : []));
    if (problems.length) problems[0].field.control.focus();
  };
  return el;
}
/* checks: [[field, () => message or ""]]. Returns true when everything is fine. */
function validate(summary, checks) {
  const problems = [];
  for (const [f, check] of checks) {
    const message = check();
    setError(f, message);
    if (message) problems.push({ field: f, message });
  }
  summary.show(problems);
  return problems.length === 0;
}

/* ------------------------------------------------------------------ tables */
/* columns: {key, label, cell(row), sort(row) (optional), wrap, first}. The head stays in place when sorted, so focus is kept. */
function makeTable({ caption, columns, empty, sort = null }) {
  const state = { key: sort ? sort.key : null, dir: sort ? sort.dir : 1 };
  let rows = [];
  const tbody = h("tbody");
  const marks = [];
  const ths = columns.map((c) => {
    if (!c.sort) return h("th", { scope: "col" }, c.label);
    const th = h("th", { scope: "col", "aria-sort": "none" }, h("button", { type: "button", class: "ad-sort", onclick: () => {
      if (state.key === c.key) state.dir = -state.dir; else { state.key = c.key; state.dir = c.first || 1; }
      mark(); draw();
      announce(`Sorted by ${c.label}, ${state.dir > 0 ? "ascending" : "descending"}.`);
    } }, c.label, h("span", { class: "ad-sort-icon", "aria-hidden": "true" }, icon("arrow-up-down"), icon("arrow-up"), icon("arrow-down"))));
    marks.push([c, th]);
    return th;
  });
  const mark = () => { for (const [c, th] of marks) th.setAttribute("aria-sort", state.key === c.key ? (state.dir > 0 ? "ascending" : "descending") : "none"); };
  const table = h("table", { class: "ad-table" }, h("caption", { class: "sr-only" }, caption), h("thead", null, h("tr", null, ths)), tbody);
  const none = h("div", { class: "ad-empty" }, icon("search"), h("p", null, empty));
  const el = h("div", { class: "ad-table-wrap" }, table, none);
  function draw() {
    const col = columns.find((c) => c.key === state.key);
    const list = rows.slice();
    if (col && col.sort) {
      list.sort((a, b) => {
        const x = col.sort(a), y = col.sort(b);
        const r = typeof x === "number" && typeof y === "number" ? x - y : String(x ?? "").localeCompare(String(y ?? ""), undefined, { sensitivity: "base", numeric: true });
        return r * state.dir;
      });
    }
    tbody.replaceChildren(...list.map((r) => h("tr", null, columns.map((c) => {
      const td = h("td", { class: c.wrap ? "wrap" : "" }, c.cell(r));
      td.setAttribute("data-label", c.label);
      return td;
    }))));
    table.hidden = list.length === 0;
    none.hidden = list.length > 0;
  }
  mark();
  return { el, setRows(next) { rows = next; draw(); } };
}

function downloadCsv(name, headers, data) {
  const cell = (v) => {
    let s = String(v ?? "");
    if (typeof v !== "number" && /^[=+\-@\t\r]/.test(s)) s = "'" + s;  // never let a spreadsheet run a value as a formula
    return /[",\n\r]/.test(s) ? '"' + s.replaceAll('"', '""') + '"' : s;
  };
  const text = [headers, ...data].map((r) => r.map(cell).join(",")).join("\r\n");
  const url = URL.createObjectURL(new Blob(["﻿" + text], { type: "text/csv;charset=utf-8" }));
  const a = h("a", { href: url, download: name, class: "sr-only" });
  document.body.append(a);
  a.click();
  a.remove();
  setTimeout(() => URL.revokeObjectURL(url), 2000);
  toast(`Exported ${data.length} row${data.length === 1 ? "" : "s"} to ${name}.`);
}
const exportButton = (label, name, headers, rows) => button(label, async () => downloadCsv(name, headers, rows()), "ghost small", "download");

/* ------------------------------------------------------------------ menus */
/* The "more" menu of a row. A native <details>, so it opens with Enter or Space, and Escape closes it. */
function rowMenu(who, items) {
  const menu = h("details", { class: "ad-menu" },
    h("summary", { class: "btn ghost small icon-only", "aria-label": "More actions for " + who }, icon("more-horizontal")),
    h("div", { class: "ad-menu-list" }, items.map((i) => h("button", { type: "button", class: "ad-menu-item" + (i.danger ? " danger" : ""),
      onclick: (e) => { menu.open = false; run(e.currentTarget, i.onclick); } }, icon(i.icon), i.label))));
  return menu;
}
document.addEventListener?.("click", (e) => {
  for (const d of document.querySelectorAll("details.ad-menu[open]")) if (!d.contains(e.target)) d.open = false;
});
document.addEventListener?.("keydown", (e) => {
  if (e.key !== "Escape") return;
  for (const d of document.querySelectorAll("details.ad-menu[open]")) { d.open = false; d.querySelector("summary").focus(); }
});

/* ------------------------------------------------------------------ dialogs */
function openDialog(el, title, ...content) {
  el.replaceChildren(h("h2", { id: el.id + "-title" }, title), ...nodes(content));
  if (!el.open) el.showModal();
}

/* Ask before a destructive step. `typed` makes the person type a name first (for what cannot be undone). */
function confirmDialog({ title, body, confirmLabel = "Confirm", danger = false, typed = "" }) {
  if (!typed && typeof UI !== "undefined" && UI.confirm) return UI.confirm({ title, body, confirmLabel, danger });
  if (typeof HTMLDialogElement === "undefined") return Promise.resolve(confirm(`${title}\n${body || ""}`));
  return new Promise((resolve) => {
    let ok = false;
    const word = input("confirm-word", { autocomplete: "off", autocapitalize: "off", spellcheck: "false" });
    const wordField = typed ? field(`Type "${typed}" to confirm`, word) : null;
    const go = h("button", { type: "button", class: "btn " + (danger ? "danger" : ""), disabled: !!typed, onclick: () => { ok = true; confirmBox.close(); } }, confirmLabel);
    const cancel = h("button", { type: "button", class: "btn ghost", onclick: () => confirmBox.close() }, "Cancel");
    word.addEventListener("input", () => { go.disabled = word.value.trim().toLowerCase() !== typed.toLowerCase(); });
    confirmBox.addEventListener("close", () => { confirmBox.replaceChildren(); resolve(ok); }, { once: true });
    openDialog(confirmBox, title, body ? h("p", null, body) : null, wordField, h("div", { class: "actions" }, go, cancel));
    (typed ? word : danger ? cancel : go).focus();
  });
}

/* Resolves once the password has been accepted again. */
function askPassword() {
  return new Promise((resolve, reject) => {
    let confirmed = false;
    const password = passwordField("Password", "reauth-password", { autocomplete: "current-password", required: true });
    const summary = errorSummary();
    const problem = h("p", { class: "error ad-err", role: "alert" });
    const form = h("form", {
      novalidate: true,
      onsubmit: async (e) => {
        e.preventDefault();
        problem.textContent = "";
        if (!validate(summary, [[password, () => (password.control.value ? "" : "Enter your password.")]])) return;
        try {
          await api("/reauth", { method: "POST", body: { password: password.control.value } });
          confirmed = true;
          reauthDialog.close();
        } catch (err) { problem.textContent = err.message; password.control.value = ""; password.control.focus(); }
      },
    },
      h("p", null, "This change needs your password again."), summary, password, problem,
      h("div", { class: "actions" }, h("button", { type: "submit", class: "btn" }, "Confirm"),
        h("button", { type: "button", class: "btn ghost", onclick: () => reauthDialog.close() }, "Cancel")));
    reauthDialog.addEventListener("close", () => {
      reauthDialog.replaceChildren();
      confirmed ? resolve() : reject(new Silent());
    }, { once: true });
    openDialog(reauthDialog, "Confirm it's you", form);
    password.control.focus();
  });
}

/* A value the server will not show again. */
function showOnce(title, text, items) {
  openDialog(dialog, title, h("p", null, text),
    h("div", { class: "callout ad-callout warn" }, icon("alert-triangle"), h("div", { class: "ad-callout-body" }, h("p", null, "Shown only now. Closing this window removes it for good."))),
    items.map(([label, value], n) => h("div", { class: "field" }, h("span", { class: "ad-label", id: "once-label-" + n }, label),
      h("code", { class: "once", "aria-labelledby": "once-label-" + n }, value),
      h("div", { class: "actions" }, button("Copy", async () => copyText(value, label + " copied."), "ghost small", "copy")))),
    h("div", { class: "actions" }, button("Done", async () => dialog.close(), "")));
}
dialog.addEventListener("close", () => dialog.replaceChildren());

/* ------------------------------------------------------------------ api */
async function api(path, { method = "GET", body } = {}) {
  const options = { method, credentials: "same-origin", headers: {} };
  if (body !== undefined) { options.body = JSON.stringify(body); options.headers["Content-Type"] = "application/json"; }
  const r = await fetch("/api/admin" + path, options);
  const data = (r.headers.get("content-type") || "").includes("json") ? await r.json() : {};
  if (r.ok) return data;
  if (r.status === 403 && r.headers.get("X-Reauth-Required")) {
    await askPassword();
    return api(path, { method, body });
  }
  if (r.status === 403 && path !== "/login") {
    showLogin(me ? "Your administrator session has ended. Please sign in again." : "");
    throw new Silent();
  }
  const detail = Array.isArray(data.detail) ? data.detail.map((d) => d.msg).join(". ") : data.detail;
  const error = new Error(detail || "Something went wrong.");
  error.status = r.status;
  throw error;
}

/* ------------------------------------------------------------------ sign-in */
function showLogin(message = "") {
  me = null;
  shown = "";
  if (dialog.open) dialog.close();
  if (reauthDialog.open) reauthDialog.close();
  $("topbar").hidden = true;
  document.title = "Sign in · Casewright administration";
  const email = field("Email", input("email", { type: "email", autocomplete: "username", required: true, maxlength: 200 }));
  const password = passwordField("Password", "password", { autocomplete: "current-password", required: true });
  const code = field("Two-factor code", input("code", { inputmode: "numeric", autocomplete: "one-time-code", required: true, maxlength: 7 }), "6 digits from your authenticator app");
  const problem = h("p", { class: "error ad-err", role: "alert" }, message);
  const submit = h("button", { type: "submit", class: "btn big" }, "Sign in");
  const heading = h("h1", { tabindex: "-1" }, "Administrator sign-in");
  const form = h("form", {
    class: "ad-card ad-login",
    onsubmit: async (e) => {
      e.preventDefault();
      submit.disabled = true;
      problem.textContent = "";
      try {
        await api("/login", { method: "POST", body: { email: email.control.value, password: password.control.value, code: code.control.value.replace(/\s/g, "") } });
        await start();
      } catch (err) {
        problem.textContent = err.message;
        code.control.value = "";
        submit.disabled = false;
        code.control.focus();
      }
    },
  }, heading, email, password, code, problem, h("div", { class: "actions" }, submit, h("a", { href: "/" }, "Back to Casewright")));
  app.replaceChildren(h("div", { class: "ad-login-wrap" }, form));
  (message ? heading : email.control).focus();
}

$("logout").addEventListener("click", () => run(null, async () => {
  await api("/logout", { method: "POST" });
  showLogin("You are signed out.");
}));

/* Change the signed-in administrator's own password. The other sessions of this account end. */
function showChangePassword() {
  const current = passwordField("Current password", "pw-current", { autocomplete: "current-password", required: true });
  const next = passwordField("New password", "pw-new", { autocomplete: "new-password", required: true, minlength: 8 }, "At least 8 characters, and not a common one.");
  const again = passwordField("New password again", "pw-again", { autocomplete: "new-password", required: true, minlength: 8 });
  const summary = errorSummary();
  const problem = h("p", { class: "error ad-err", role: "alert" });
  const form = h("form", {
    novalidate: true,
    onsubmit: async (e) => {
      e.preventDefault();
      problem.textContent = "";
      const ok = validate(summary, [
        [current, () => (current.control.value ? "" : "Enter your current password.")],
        [next, () => (next.control.value.length >= 8 ? "" : "Use at least 8 characters.")],
        [again, () => (again.control.value === next.control.value ? "" : "The two new passwords don't match.")],
      ]);
      if (!ok) return;
      try {
        await api("/password", { method: "POST", body: { current_password: current.control.value, new_password: next.control.value } });
        dialog.close();
        toast("Password changed. Your other sessions were signed out.");
        announce("Password changed.");
      } catch (err) {
        if (err.silent) return;
        problem.textContent = err.message;
        current.control.value = "";
        current.control.focus();
      }
    },
  },
    h("p", { class: "muted" }, "Changing it signs you out on your other devices."), summary, current, next, again, problem,
    h("div", { class: "actions" }, h("button", { type: "submit", class: "btn" }, "Change password"),
      h("button", { type: "button", class: "btn ghost", onclick: () => dialog.close() }, "Cancel")));
  openDialog(dialog, "Change your password", form);
  current.control.focus();
}

$("changePw").addEventListener("click", showChangePassword);

/* ------------------------------------------------------------------ shell */
const THEME_NAME = { light: "Light", dark: "Dark", system: "System" };
function syncTheme() {
  const now = window.getTheme ? window.getTheme() : "system";
  for (const b of document.querySelectorAll("[data-theme-set]")) b.setAttribute("aria-pressed", String(b.getAttribute("data-theme-set") === now));
}
for (const b of document.querySelectorAll("[data-theme-set]")) {
  b.addEventListener("click", () => {
    const t = b.getAttribute("data-theme-set");
    if (window.setTheme) window.setTheme(t);
    syncTheme();
    announce(`Appearance: ${THEME_NAME[t]}.`);
  });
}
syncTheme();

const side = $("topbar");
const menuBtn = $("menuBtn");
function setMenu(open) {
  if (open) side.setAttribute("data-open", ""); else side.removeAttribute("data-open");
  menuBtn.setAttribute("aria-expanded", String(open));
  app.inert = open;  // the phone menu covers the page, so the page must not take focus
}
menuBtn.addEventListener("click", () => setMenu(!side.hasAttribute("data-open")));
window.addEventListener("keydown", (e) => { if (e.key === "Escape" && side.hasAttribute("data-open")) { setMenu(false); menuBtn.focus(); } });
$("skip").addEventListener("click", (e) => { e.preventDefault(); app.focus(); });
