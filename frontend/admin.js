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
  use.setAttribute("href", "/static/icons.svg#i-" + name);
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

/* ------------------------------------------------------------------ sections */
let pageHeading = "";  // the h1 text of the section on screen
function pageHead(title, ...actions) {
  const h1 = h("h1", { tabindex: "-1" }, title);
  const wrap = h("div", { class: "ad-pagehead" }, h1, actions.length ? h("div", { class: "ad-pagehead-actions" }, actions) : null);
  wrap.heading = h1;
  return wrap;
}

/* ---- overview */
function meter(value, max, label, soft = 0.8, hard = 0.95) {
  return h("meter", { min: 0, max: max || 1, low: (max || 1) * soft, high: (max || 1) * hard, optimum: 0, value: Math.min(value, max || 1), "aria-label": label }, `${value} of ${max}`);
}

function statCard(id, title, big, badgeNode, ...rest) {
  return h("section", { class: "ad-card ad-stat", "aria-labelledby": "stat-" + id },
    h("h2", { id: "stat-" + id, class: "ad-stat-title" }, title), h("p", { class: "ad-stat-big" }, big), badgeNode, rest);
}

const kv = (rows) => h("dl", { class: "ad-kv" }, rows.map(([k, v]) => [h("dt", null, k), h("dd", null, v)]));

async function viewOverview() {
  const [o, pr, inv] = await Promise.allSettled([api("/overview"), api("/providers"), api("/invitations")]);
  if (o.status === "rejected") throw o.reason;
  const ov = o.value || {};
  const users = ov.users || {}, cases = ov.cases || {};
  const providers = pr.status === "fulfilled" ? ((pr.value && pr.value.providers) || []) : null;
  const invitations = inv.status === "fulfilled" ? ((inv.value && inv.value.invitations) || []) : null;
  const scan = ov.last_scan;

  /* providers */
  const live = providers ? providers.filter((p) => p.enabled) : [];
  const failing = live.filter((p) => !p.has_key || (p.last_test_at !== null && p.last_test_at !== undefined && !p.last_test_ok));
  const untested = live.filter((p) => !failing.includes(p) && (p.last_test_at === null || p.last_test_at === undefined));
  const healthy = live.length - failing.length - untested.length;
  /* limits */
  const limited = providers ? providers.filter((p) => p.limit_in_force) : [];
  const nearLimit = limited.filter((p) => pct(p.used_today || 0, p.limit_in_force) >= 80);
  const pending = invitations ? invitations.filter((i) => i.active) : [];

  const alerts = [];
  if (ov.demo_mode) alerts.push(callout("warn", "Demo mode is on", "People see sample cases and no AI service is called.", ["#providers", "Add an AI provider, or change this in Settings"]));
  if (failing.length) alerts.push(callout("danger", `${failing.length} AI provider${failing.length === 1 ? "" : "s"} not working`,
    failing.map((p) => (p.has_key ? `${label(p)} failed its last test` : `${label(p)} has no API key`)).join(". ") + ".", ["#providers", "Fix it in AI providers"]));
  if (providers && !live.length && !ov.demo_mode) alerts.push(callout("warn", "No AI provider is switched on", "Cases cannot be written until one is.", ["#providers", "Set up a provider"]));
  if (untested.length) alerts.push(callout("info", `${untested.length} switched-on provider${untested.length === 1 ? " has" : "s have"} never been tested`, untested.map(label).join(", ") + ".", ["#providers", "Test the connection"]));
  if (nearLimit.length) alerts.push(callout("warn", "A daily limit is nearly used up", nearLimit.map((p) => `${label(p)}: ${pct(p.used_today || 0, p.limit_in_force)}%`).join(". ") + ". The next provider is used once it is reached.", ["#providers", "Review limits"]));
  if (cases.failed) alerts.push(callout("warn", `${number(cases.failed)} case${cases.failed === 1 ? "" : "s"} failed to write`, "Recent AI errors usually explain why.", ["#usage", "See recent AI errors"]));
  if (scan && scan.error) alerts.push(callout("danger", "The last news scan failed", scan.error, ["#audit", "Check the audit log"]));
  if (!alerts.length) alerts.push(callout("success", "Nothing needs attention", "Providers answer, limits have room and no cases are stuck."));

  const providerCard = statCard("providers", "AI providers",
    providers ? `${healthy} of ${live.length}` : "Unknown",
    providers
      ? (failing.length ? badge(`${failing.length} failing`, "bad") : untested.length ? badge(`${untested.length} not tested`, "warn") : live.length ? badge("All healthy", "ok") : badge("None switched on", "warn"))
      : badge("Could not load", "bad"),
    h("p", { class: "muted small" }, providers ? `${live.length} switched on, ${providers.length - live.length} off.` : "The provider list did not load."),
    h("a", { href: "#providers" }, "Open AI providers"));

  const usageCard = statCard("usage", "Daily usage vs limit", limited.length ? `${limited.length} limit${limited.length === 1 ? "" : "s"}` : "No limits",
    nearLimit.length ? badge(`${nearLimit.length} near the limit`, "warn") : limited.length ? badge("Room left", "ok") : badge("Unlimited", "neutral"),
    limited.length ? h("ul", { class: "ad-meters" }, limited.slice(0, 4).map((p) => {
      const used = p.used_today || 0, share = pct(used, p.limit_in_force);
      return h("li", null, h("span", { class: "ad-meter-label" }, h("span", null, label(p)), h("span", { class: "muted" }, `${number(used)} of ${number(p.limit_in_force)} (${share}%)`)),
        meter(used, p.limit_in_force, `${label(p)}: ${share}% of the daily limit used`));
    })) : h("p", { class: "muted small" }, "Set a daily request limit on a provider to see it here."),
    h("a", { href: "#usage" }, "Open usage"));

  const failedCard = statCard("failed", "Failed jobs", number(cases.failed),
    cases.failed ? badge("Needs a look", "bad") : badge("None", "ok"),
    h("p", { class: "muted small" }, `${number(cases.queued)} queued, ${number(cases.running)} being written, ${number(cases.ready)} ready.`),
    h("a", { href: "#usage" }, "See recent AI errors"));

  const inviteCard = statCard("invites", "Pending invitations", invitations ? number(pending.length) : "Unknown",
    invitations ? (pending.length ? badge("Waiting to be used", "info") : badge("None open", "neutral")) : badge("Could not load", "bad"),
    h("p", { class: "muted small" }, invitations ? `${number(invitations.length)} created in total.` : "The invitation list did not load."),
    h("a", { href: "#invitations" }, "Manage invitations"));

  return [
    pageHead("Overview"),
    h("div", { class: "ad-alerts" }, alerts),
    h("div", { class: "ad-stats" }, providerCard, usageCard, failedCard, inviteCard),
    h("section", { class: "ad-card", "aria-labelledby": "plat" }, h("h2", { id: "plat" }, "Platform"),
      kv([["Users", number(users.total)], ["Disabled users", number(users.disabled)], ["Administrators", number(users.admins)], ["Cases", number(cases.total)],
        ["Database", ov.database === "postgres" ? "PostgreSQL" : "SQLite"],
        ["Last news scan", scan ? `${when(scan.started_at)}, ${scan.finished_at ? `finished, ${number(scan.items_flagged)} idea(s) flagged` : "not finished"}` : "No news scan has run yet"]])),
  ];
}

/* ---- providers */
const TASKS = { writing: "Content", screening: "News screening" };
// Several entries can share a service name (one per model), so name the model too.
const label = (p) => (p.model_writing ? `${p.name}: ${p.model_writing}` : p.name);
const inOrder = (providers, task) => providers.filter((p) => p[task + "_priority"] !== null)
  .sort((a, b) => a[task + "_priority"] - b[task + "_priority"] || a.created_at - b.created_at);
const flags = (p) => [!p.enabled ? badge("off", "neutral") : null, !p.has_key ? badge("no key", "bad") : null];

function orderCard(providers, task) {
  const list = inOrder(providers, task);
  const move = (i, step) => async () => {
    const ids = list.map((p) => p.id);
    [ids[i], ids[i + step]] = [ids[i + step], ids[i]];
    await api("/providers/order", { method: "PUT", body: { task, ids } });
    await render();
  };
  return h("div", { class: "ad-card" }, h("h3", null, TASKS[task] + " order"),
    list.length ? h("ol", { class: "order" }, list.map((p, i) => {
      const up = button("Up", move(i, -1));
      const down = button("Down", move(i, 1));
      up.setAttribute("aria-label", `Move ${label(p)} up`);
      down.setAttribute("aria-label", `Move ${label(p)} down`);
      up.hidden = i === 0;
      down.hidden = i === list.length - 1;
      return h("li", null, h("span", null, `${i + 1}. ${label(p)}`), flags(p), up, down);
    })) : h("p", { class: "muted" }, task === "writing" ? "No provider is chosen for content." : "No provider chosen: screening uses the content providers."),
    h("p", { class: "muted small" }, "The first one is tried first. The next is used when one is limited or unavailable."));
}

/* The providers one step of case writing tries first. */
function jobCard(providers, job, ids) {
  const byId = new Map(providers.map((p) => [p.id, p]));
  const list = ids.map((id) => byId.get(id)).filter(Boolean);
  const save = async (next) => {
    await api("/providers/order", { method: "PUT", body: { task: job.id, ids: next } });
    await render();
  };
  const current = () => list.map((p) => p.id);
  const others = providers.filter((p) => p.kind !== "groq" && !ids.includes(p.id));
  const add = h("select", { id: "job-" + job.id, "aria-label": "Add a provider for " + job.label },
    h("option", { value: "" }, "Add a provider…"), others.map((p) => h("option", { value: p.id }, label(p))));
  add.addEventListener("change", () => { if (add.value) run(add, () => save([...current(), add.value])); });
  return h("div", { class: "ad-card" }, h("h3", null, job.label),
    list.length ? h("ol", { class: "order" }, list.map((p, i) => {
      const up = button("Up", () => {
        const next = current();
        [next[i - 1], next[i]] = [next[i], next[i - 1]];
        return save(next);
      });
      const remove = button("Remove", () => save(current().filter((id) => id !== p.id)));
      up.setAttribute("aria-label", `Move ${label(p)} up`);
      remove.setAttribute("aria-label", `Remove ${label(p)} from ${job.label}`);
      up.hidden = i === 0;
      return h("li", null, h("span", null, `${i + 1}. ${label(p)}`), flags(p), up, remove);
    })) : h("p", { class: "muted small" }, "Uses the content order."),
    others.length ? add : null);
}

let presets = [];
let providerCache = [];
let hasLimits = false;  // false while a server from before daily limits is still running

const testBadge = (p) => (p.last_test_at === null || p.last_test_at === undefined ? badge("Not tested", "neutral", null)
  : p.last_test_ok ? badge("Test passed", "ok") : badge("Test failed", "bad"));

/* Add (no argument) or edit a provider. The stored key is never sent to the page. */
function providerForm(p) {
  const kind = h("select", { id: "p-kind", disabled: !!p }, presets.map((x) => h("option", { value: x.kind }, x.name)));
  if (p) kind.value = p.kind;
  const name = input("p-name", { maxlength: 80, value: p ? p.name : "" });
  const url = input("p-url", { type: "url", maxlength: 300, placeholder: "https://…", value: p ? p.base_url : "" });
  const keyField = passwordField("API key", "p-key", { autocomplete: "new-password", maxlength: 500, spellcheck: "false" },
    p && p.has_key ? "Leave empty to keep the stored key." : "Stored encrypted and never shown again.");
  const key = keyField.control;
  const writing = input("p-writing", { maxlength: 200, value: p ? p.model_writing : "" });
  const screening = input("p-screening", { maxlength: 200, value: p ? p.model_screening : "" });
  const maxIn = input("p-maxin", { type: "number", min: 1000, max: 2000000, value: (p && p.max_input_chars) || "" });
  const maxOut = input("p-maxout", { type: "number", min: 256, max: 200000, value: (p && p.max_output_tokens) || "" });
  const dailyLimit = input("p-daily", { type: "number", min: 1, max: 1000000, value: (p && p.daily_limit) || "" });
  const [forWritingRow, forWriting] = checkbox("p-for-writing", "Content: cases and study materials", p ? p.writing_priority !== null : true);
  const [forScreeningRow, forScreening] = checkbox("p-for-screening", "Use for news screening", p ? p.screening_priority !== null : true);
  const [enabledRow, enabled] = checkbox("p-enabled", "Switched on", p ? p.enabled : false);
  const [removeRow, removeKey] = checkbox("p-remove-key", "Remove the stored key", false);
  const urlField = field("Address", url, p ? "Changing it needs the API key again." : "Public https address of an OpenAI-compatible API.");
  const keyLabel = keyField.querySelector("label");

  /* Adding a model for a service that already has a saved key: offer that key. One key serves many models, and the
     key itself never reaches this page. Entries are grouped by the end of the key, so each key is listed once. */
  const savedKeys = () => {
    const found = new Map();
    for (const x of providerCache) {
      if (x.kind !== kind.value || !x.has_key || (kind.value === "custom" && x.base_url !== url.value.trim())) continue;
      const id = x.key_last4 ? x.base_url + "|" + x.key_last4 : x.id;
      if (!found.has(id)) found.set(id, { from: x, models: 0 });
      found.get(id).models += 1;
    }
    return [...found.values()];
  };
  const savedSelect = h("select", { id: "p-saved", "aria-label": "Saved key" });
  const radio = (value, text) => {
    const r = h("input", { type: "radio", name: "p-keymode", id: "p-keymode-" + value, value });
    return [h("label", { class: "inline", for: r.id }, r, text), r];
  };
  const [useSavedRow, useSaved] = radio("saved", "Use a key already saved");
  const [useNewRow, useNew] = radio("new", "Use a different key (stored encrypted, never shown again)");
  const savedBox = h("div", { class: "field" }, savedSelect);
  const keyChoice = h("fieldset", { class: "choose" }, h("legend", null, "API key"), useSavedRow, savedBox, useNewRow);
  const syncKey = () => {
    const keys = p ? [] : savedKeys();
    savedSelect.replaceChildren(...keys.map((k) => h("option", { value: k.from.id },
      `${k.from.name}${k.from.key_last4 ? " key …" + k.from.key_last4 : ""} (${k.models} model${k.models === 1 ? "" : "s"})`)));
    const choice = keys.length > 0;
    keyChoice.hidden = !choice;
    if (choice && !useSaved.checked && !useNew.checked) useSaved.checked = true;
    const reuse = choice && useSaved.checked;
    savedBox.hidden = !reuse;
    keyField.hidden = reuse;
    keyLabel.className = choice ? "sr-only" : "";  // the group above already says "API key"
  };
  for (const el of [useSaved, useNew]) el.addEventListener("change", syncKey);
  url.addEventListener("input", syncKey);

  const more = h("textarea", { id: "p-more", rows: 4, maxlength: 4000, spellcheck: "false", placeholder: "another-model:free\nand-another:free" });
  const moreField = field("More models from this service", more, "Optional: one model ID per line. Each becomes its own entry with the same key.");
  const kindChanged = () => {
    urlField.hidden = kind.value !== "custom";
    syncKey();
    if (!p) {
      forWriting.checked = kind.value !== "groq";  // Groq's free limits suit screening only
      name.placeholder = presets.find((x) => x.kind === kind.value).name;
    }
  };
  kind.addEventListener("change", kindChanged);
  kindChanged();

  const priority = (task, wanted) => {
    const current = p ? p[task + "_priority"] : null;
    if (!wanted) return null;
    if (current !== null) return current;
    return Math.min(1000, Math.max(-1, ...providerCache.map((x) => (x[task + "_priority"] ?? -1))) + 1);
  };
  const problem = h("p", { class: "error ad-err", role: "alert" });
  const submit = h("button", { type: "submit", class: "btn" }, p ? "Save changes" : "Add provider");
  const cancel = h("button", { type: "button", class: "btn ghost", onclick: () => dialog.close() }, "Cancel");
  const form = h("form", {
    autocomplete: "off",
    onsubmit: async (e) => {
      e.preventDefault();
      submit.disabled = true;
      problem.textContent = "";
      const body = {
        model_writing: writing.value.trim(), model_screening: screening.value.trim(),
        writing_priority: priority("writing", forWriting.checked), screening_priority: priority("screening", forScreening.checked),
        enabled: enabled.checked,
        max_input_chars: maxIn.value ? Number(maxIn.value) : null, max_output_tokens: maxOut.value ? Number(maxOut.value) : null,
      };
      if (hasLimits) body.daily_limit = dailyLimit.value ? Number(dailyLimit.value) : null;
      if (name.value.trim()) body.name = name.value.trim();
      if (kind.value === "custom") body.base_url = url.value.trim();
      if (!p && !keyChoice.hidden && useSaved.checked) body.use_key_from = savedSelect.value;
      else if (key.value.trim()) body.api_key = key.value.trim();
      else if (p && removeKey.checked) body.api_key = "";
      if (!p) body.kind = kind.value;
      const extra = p ? [] : [...new Set(more.value.split("\n").map((m) => m.trim()).filter(Boolean))].filter((m) => m !== body.model_writing);
      if (extra.length > 20) { problem.textContent = "Add at most 20 more models at a time."; submit.disabled = false; return; }
      let created = 0;
      try {
        const first = await api(p ? `/providers/${encodeURIComponent(p.id)}` : "/providers", { method: p ? "PATCH" : "POST", body });
        created = 1;
        key.value = "";
        // The other models reuse the first entry's key. They are used for case writing, and the first entry keeps news screening.
        for (const model of extra) {
          const copy = { ...body, use_key_from: first.id, model_writing: model, model_screening: "", screening_priority: null,
            writing_priority: body.writing_priority === null ? null : body.writing_priority + created };
          delete copy.api_key;
          await api("/providers", { method: "POST", body: copy });
          created += 1;
        }
        dialog.close();
        const message = p ? "Saved. The change applies to the next AI call."
          : created > 1 ? `Added ${created} models with one key. Test each connection, then switch them on.` : "Added. Test the connection, then switch it on.";
        toast(message);
        announce(message);
        await render();
      } catch (err) {
        if (!err.silent) problem.textContent = err.message;
        if (created > 0 && !p) {  // part of the list was added: do not add it twice
          problem.textContent = `Added ${created} of ${1 + extra.length} models, then it stopped. ${problem.textContent}`.trim();
          cancel.textContent = "Close";
          await run(null, render);
        } else submit.disabled = false;
      }
    },
  },
    field("Service", kind), field("Name", name, "Shown to users as the service receiving their material."), urlField,
    keyChoice, keyField,
    p && p.has_key ? removeRow : null,
    field("Model", writing, "Model ID exactly as the service writes it."),
    p ? null : moreField,
    field("Screening model", screening, "Optional."),
    forWritingRow, forScreeningRow, enabledRow,
    hasLimits ? field("Daily request limit", dailyLimit, "Optional: the next provider is used once this many requests were sent in 24 hours.") : null,
    h("details", { class: "ad-details" }, h("summary", null, "Size limits (optional)"),
      field("Longest input, in characters", maxIn), field("Longest reply, in tokens", maxOut)),
    problem,
    h("div", { class: "actions" }, submit, cancel));
  openDialog(dialog, p ? "Edit " + p.name : "Add an AI provider", form);
}

let testResults = {};  // last connection test seen on this page, by provider id

async function testProvider(p, result, host) {
  result.replaceChildren(h("span", { class: "spinner dark", "aria-hidden": "true" }), "Testing…");
  const r = await api(`/providers/${encodeURIComponent(p.id)}/test`, { method: "POST" });
  p.last_test_at = Date.now() / 1000;
  p.last_test_ok = r.ok;
  p.last_test_error = r.error;
  host.replaceChildren(testBadge(p));
  testResults[p.id] = r.ok ? ["ok", `Answered in ${number(r.latency_ms)} ms.`] : ["bad", r.error || "The test failed."];
  showTest(result, p.id);
  announce(`${label(p)}: ${testResults[p.id][1]}`);
}
function showTest(result, id) {
  const t = testResults[id];
  result.replaceChildren(...nodes(t ? [icon(t[0] === "ok" ? "check-circle" : "alert-circle"), h("span", { class: "ad-test-" + t[0] }, (t[0] === "ok" ? "Connected. " : "Failed: ") + t[1])] : []));
}

async function viewProviders() {
  const data = await api("/providers");
  presets = data.presets;
  providerCache = data.providers;
  hasLimits = !!data.jobs;
  const stepsOf = (p) => (data.jobs || []).filter((job) => (data.routes[job.id] || []).includes(p.id)).map((job) => job.label);

  const table = makeTable({
    caption: "AI providers", empty: "No provider yet. Add one, test it, then switch it on.", sort: { key: "name", dir: 1 },
    columns: [
      { key: "name", label: "Provider", sort: (p) => label(p), wrap: true, cell: (p) => [h("strong", null, label(p)), h("br"),
        h("span", { class: "muted small" }, p.kind + " · used for " + ([...Object.keys(TASKS).filter((t) => p[t + "_priority"] !== null).map((t) => TASKS[t]), ...stepsOf(p)].map((t) => t.toLowerCase()).join(", ") || "nothing")),
        p.base_url ? [h("br"), h("span", { class: "muted small ad-mono" }, p.base_url)] : null] },
      { key: "status", label: "Status", sort: (p) => (p.enabled ? 0 : 1), cell: (p) => {
        const host = h("span", null, testBadge(p));
        const result = h("p", { class: "ad-test", role: "status" });
        showTest(result, p.id);
        p._host = host; p._result = result;
        return [p.enabled ? badge("On", "ok") : badge("Off", "neutral"), " ", host, result,
          !testResults[p.id] && p.last_test_at ? h("p", { class: "muted small" }, "Last test " + when(p.last_test_at) + (p.last_test_error ? ": " + p.last_test_error : "")) : null];
      } },
      { key: "key", label: "API key", cell: (p) => (p.has_key
        ? h("span", { class: "ad-mask" }, h("span", { "aria-hidden": "true" }, "••••••••"), p.key_last4 ? h("span", { class: "ad-mono" }, p.key_last4) : null, h("span", { class: "sr-only" }, p.key_last4 ? `Stored, ends in ${p.key_last4}` : "Stored"))
        : badge("No key", "bad")) },
      { key: "model", label: "Model", wrap: true, cell: (p) => [p.model_writing || "not set", p.model_screening ? [h("br"), h("span", { class: "muted small" }, "Screening: " + p.model_screening)] : null] },
      { key: "used", label: "Requests, 24 h", sort: (p) => p.used_today || 0, cell: (p) => (p.used_today === undefined ? "" : [
        number(p.used_today) + (p.limit_in_force ? ` of ${number(p.limit_in_force)}` : ""),
        p.limit_in_force ? meter(p.used_today || 0, p.limit_in_force, `${label(p)}: ${pct(p.used_today || 0, p.limit_in_force)}% of the daily limit used`) : null]) },
      { key: "actions", label: "Actions", cell: (p) => h("div", { class: "ad-actions" },
        (() => {
          const b = button("Test connection", async () => {
            await testProvider(p, p._result, p._host);
          }, "ghost small", "refresh");
          return b;
        })(),
        button("Edit", async () => providerForm(p)),
        rowMenu(label(p), [
          { label: p.enabled ? "Switch off" : "Switch on", onclick: async () => {
            await api(`/providers/${encodeURIComponent(p.id)}`, { method: "PATCH", body: { enabled: !p.enabled } });
            await render();
            toast(`${label(p)} switched ${p.enabled ? "off" : "on"}.`, false, async () => {
              await api(`/providers/${encodeURIComponent(p.id)}`, { method: "PATCH", body: { enabled: p.enabled } });
              await render();
            });
          } },
          { label: "Remove", icon: "trash", danger: true, onclick: async () => {
            if (!await confirmDialog({ title: `Remove ${label(p)}?`, body: "Its stored API key is deleted too. This cannot be undone.", confirmLabel: "Remove provider", danger: true, typed: p.name })) return;
            await api(`/providers/${encodeURIComponent(p.id)}`, { method: "DELETE" });
            await render();
            toast(`${label(p)} removed.`);
          } },
        ])) },
    ],
  });
  table.setRows(data.providers);

  const advanced = h("details", { class: "ad-adv" }, h("summary", null, "Advanced: model routing"),
    h("p", { class: "muted small" }, "Which providers are tried first, and in what order. Most setups need nothing here."),
    h("div", { class: "ad-routes" }, orderCard(data.providers, "writing"),
      (data.jobs || []).filter((job) => job.id === "visual").map((job) => jobCard(data.providers, job, data.routes[job.id] || [])),
      orderCard(data.providers, "screening")),
    data.jobs && data.providers.length ? [
      h("h2", null, "Order for each step (optional)"),
      h("p", { class: "muted small" }, "A step tries its own providers first, then the content order. Each model is its own entry. When you add a model for a service that already has a key, choose \"Use a key already saved\", or list several models at once. Entries that share a key share the daily count, and the smallest limit applies."),
      h("div", { class: "ad-routes" }, data.jobs.filter((job) => job.id !== "visual").map((job) => jobCard(data.providers, job, data.routes[job.id] || []))),
    ] : null);

  const broken = data.providers.filter((p) => p.enabled && (!p.has_key || (p.last_test_at && !p.last_test_ok)));
  return [
    pageHead("AI providers", button("Add provider", async () => providerForm(), "", "key")),
    callout("warn", "Material leaves Casewright", "Users' material is sent to these services. Free tiers may keep it or use it for training (Google's unpaid Gemini terms say so, and restrict users in the EEA, UK and Switzerland). Check each service's terms."),
    broken.length ? callout("danger", `${broken.length} switched-on provider${broken.length === 1 ? " is" : "s are"} not working`, broken.map(label).join(", ") + ". Test the connection or fix the key.") : null,
    h("div", { class: "ad-card ad-flush" }, table.el), advanced,
  ];
}

/* ---- users */
const usersUi = { q: "", role: "all", status: "all" };
const tool = (text, control) => h("div", { class: "ad-tool" }, h("label", { for: control.id }, text), control);
const selectOf = (id, options, value, onchange) => {
  const el = h("select", { id }, options.map(([v, l]) => h("option", { value: v }, l)));
  el.value = value;
  el.addEventListener("change", () => onchange(el.value));
  return el;
};

async function viewUsers() {
  const { users } = await api("/users");
  const count = h("p", { class: "ad-count", role: "status" });
  const act = (u, path, message) => async () => {
    await api(`/users/${encodeURIComponent(u.id)}${path}`, { method: "POST" });
    toast(message);
  };
  const setDisabled = async (u, disabled) => {
    await api(`/users/${encodeURIComponent(u.id)}`, { method: "PATCH", body: { disabled } });
    await render();
  };
  const table = makeTable({
    caption: "People with an account", empty: "No one matches these filters.", sort: { key: "name", dir: 1 },
    columns: [
      { key: "name", label: "Person", sort: (u) => u.name || u.email, wrap: true, cell: (u) => [h("strong", null, u.name), h("br"), u.email, u.institution ? [h("br"), h("span", { class: "muted" }, u.institution)] : null] },
      { key: "role", label: "Role", sort: (u) => u.role, cell: (u) => [u.role === "admin" ? badge("Admin", "info", "shield") : badge("User", "neutral", null),
        u.disabled ? [" ", badge("Disabled", "bad", "lock")] : null, u.must_change_password ? [" ", badge("Must change password", "warn")] : null] },
      { key: "cases", label: "Cases", sort: (u) => u.cases || 0, first: -1, cell: (u) => number(u.cases) },
      { key: "joined", label: "Joined", sort: (u) => u.created_at || 0, first: -1, cell: (u) => when(u.created_at) },
      { key: "last", label: "Last sign-in", sort: (u) => u.last_login_at || 0, first: -1, cell: (u) => when(u.last_login_at) },
      { key: "actions", label: "Actions", cell: (u) => {
        const self = u.id === me.id;
        return h("div", { class: "ad-actions" }, self ? badge("You", "neutral", null) : null,
          rowMenu(u.name || u.email, [
            ...(self ? [] : [{ label: u.disabled ? "Enable" : "Disable", icon: u.disabled ? "check-circle" : "lock", onclick: async () => {
              if (!u.disabled && !await confirmDialog({ title: `Disable ${u.email}?`, body: "They are signed out at once and cannot sign in until you enable them again.", confirmLabel: "Disable", danger: true })) return;
              await setDisabled(u, !u.disabled);
              toast(`${u.email} ${u.disabled ? "enabled" : "disabled"}.`, false, !u.disabled ? () => setDisabled(u, false) : null);
            } }]),
            ...(self || u.role === "admin" ? [] : [{ label: "Reset password", icon: "key", onclick: async () => {
              if (!await confirmDialog({ title: `Reset the password of ${u.email}?`, body: "It is replaced with a temporary one.", confirmLabel: "Reset password", danger: true })) return;
              const r = await api(`/users/${encodeURIComponent(u.id)}/reset-password`, { method: "POST" });
              if (r.email_error) lastEmailError = r.email_error;
              await render();
              showOnce("Temporary password", r.emailed ? `Emailed to ${u.email}. It is also shown here, only now, and they must change it when they sign in.` : `Email did not send${r.email_error ? " (" + r.email_error + ")" : ""}. Give this to ${u.email} privately. It is shown only now, and they must change it when they sign in.`, [["Temporary password", r.temporary_password]]);
            } }]),
            { label: self ? "End my other sessions" : "End sessions", icon: "log-out", onclick: act(u, "/end-sessions", "Sessions ended.") },
          ]));
      } },
    ],
  });
  const draw = () => {
    const q = usersUi.q.trim().toLowerCase();
    const list = users.filter((u) => (!q || [u.name, u.email, u.institution].some((s) => String(s || "").toLowerCase().includes(q)))
      && (usersUi.role === "all" || u.role === usersUi.role)
      && (usersUi.status === "all" || (usersUi.status === "disabled" ? u.disabled : usersUi.status === "change" ? u.must_change_password : !u.disabled)));
    table.setRows(list);
    count.textContent = `Showing ${list.length} of ${users.length} ${users.length === 1 ? "person" : "people"}.`;
  };
  const search = h("input", { id: "u-search", type: "search", placeholder: "Name, email or institution", autocomplete: "off", value: usersUi.q });
  search.addEventListener("input", () => { usersUi.q = search.value; draw(); });
  draw();
  return [
    pageHead("Users", exportButton("Export CSV", "casewright-users.csv", ["Name", "Email", "Institution", "Role", "Disabled", "Cases", "Joined", "Last sign-in"],
      () => users.map((u) => [u.name, u.email, u.institution, u.role, u.disabled ? "yes" : "no", u.cases || 0, when(u.created_at), when(u.last_login_at)]))),
    h("p", { class: "muted small" }, "Administrators are added and removed with the command line tool."),
    h("div", { class: "ad-toolbar", role: "search" }, tool("Search people", search),
      tool("Role", selectOf("u-role", [["all", "Everyone"], ["admin", "Administrators"], ["user", "Users"]], usersUi.role, (v) => { usersUi.role = v; draw(); })),
      tool("Status", selectOf("u-status", [["all", "Any status"], ["active", "Active"], ["disabled", "Disabled"], ["change", "Must change password"]], usersUi.status, (v) => { usersUi.status = v; draw(); }))),
    count,
    h("div", { class: "ad-card ad-flush" }, table.el),
  ];
}

/* ---- invitations */
let lastEmailError = "";  // the most recent reason an email did not send, seen while using this page
const invUi = { q: "", state: "all" };

async function viewInvitations() {
  const { invitations } = await api("/invitations");
  const email = field("Email", input("i-email", { type: "email", maxlength: 200 }), "Optional: only this address can use it.");
  const note = field("Note", input("i-note", { maxlength: 200 }), "Optional.");
  const uses = field("Number of uses", input("i-uses", { type: "number", min: 1, max: 1000, value: 1, required: true }));
  const days = field("Valid for (days)", input("i-days", { type: "number", min: 1, max: 365, value: 14, required: true }));
  const summary = errorSummary();
  const whole = (n, lo, hi) => Number.isInteger(n) && n >= lo && n <= hi;
  const form = h("form", {
    class: "ad-card",
    novalidate: true,
    onsubmit: (e) => {
      e.preventDefault();
      const ok = validate(summary, [
        [email, () => (!email.control.value.trim() || /^[^\s@]+@[^\s@]+\.[^\s@]+$/.test(email.control.value.trim()) ? "" : "Enter a full email address, or leave it empty.")],
        [uses, () => (whole(Number(uses.control.value), 1, 1000) ? "" : "Use a whole number from 1 to 1000.")],
        [days, () => (whole(Number(days.control.value), 1, 365) ? "" : "Use a whole number from 1 to 365.")],
      ]);
      if (!ok) return;
      run(e.submitter, async () => {
        const body = { note: note.control.value, max_uses: Number(uses.control.value), expires_days: Number(days.control.value) };
        if (email.control.value.trim()) body.email = email.control.value.trim();
        const r = await api("/invitations", { method: "POST", body });
        if (r.email_error) lastEmailError = r.email_error;
        await render();
        showOnce("Invitation created", r.emailed ? `Emailed to ${r.email}. The link and code are also shown here, only now.` : r.email_error ? `Email did not send (${r.email_error}). Send one of these to the person yourself. They are shown only now.` : "Send one of these to the person. They are shown only now.", [["Link", r.link], ["Code", r.code]]);
      });
    },
  },
    h("h2", null, "New invitation"), summary,
    h("div", { class: "row" }, email, note), h("div", { class: "row" }, uses, days),
    h("button", { type: "submit", class: "btn" }, icon("mail"), "Create invitation"));

  const stateOf = (i) => (i.active ? "active" : i.revoked ? "revoked" : "used");
  const count = h("p", { class: "ad-count", role: "status" });
  const table = makeTable({
    caption: "Invitations", empty: "No invitations match.", sort: { key: "expires", dir: -1 },
    columns: [
      { key: "code", label: "Code starts", sort: (i) => i.code_hint, cell: (i) => h("span", { class: "ad-mono" }, i.code_hint + "…") },
      { key: "for", label: "For", sort: (i) => i.email || "", wrap: true, cell: (i) => i.email || "any address" },
      { key: "note", label: "Note", wrap: true, cell: (i) => i.note },
      { key: "used", label: "Used", sort: (i) => i.uses, cell: (i) => `${i.uses} of ${i.max_uses}` },
      { key: "expires", label: "Expires", sort: (i) => i.expires_at || 4e12, first: -1, cell: (i) => (i.expires_at ? when(i.expires_at) : "no end date") },
      { key: "state", label: "State", sort: (i) => stateOf(i), cell: (i) => (i.active ? badge("Active", "ok") : i.revoked ? badge("Revoked", "bad", "lock") : badge("Used up or expired", "neutral", null)) },
      { key: "actions", label: "Actions", cell: (i) => (i.active ? button("Revoke", async () => {
        if (!await confirmDialog({ title: "Revoke this invitation?", body: "The code and link stop working at once. People who already registered keep their accounts.", confirmLabel: "Revoke", danger: true })) return;
        await api(`/invitations/${encodeURIComponent(i.id)}`, { method: "DELETE" });
        await render();
        toast("Invitation revoked.");
      }, "quiet small danger", "lock") : null) },
    ],
  });
  const draw = () => {
    const q = invUi.q.trim().toLowerCase();
    const list = invitations.filter((i) => (!q || [i.email, i.note, i.code_hint].some((s) => String(s || "").toLowerCase().includes(q))) && (invUi.state === "all" || stateOf(i) === invUi.state));
    table.setRows(list);
    count.textContent = `Showing ${list.length} of ${invitations.length} invitation${invitations.length === 1 ? "" : "s"}.`;
  };
  const search = h("input", { id: "i-search", type: "search", placeholder: "Email, note or code", autocomplete: "off", value: invUi.q });
  search.addEventListener("input", () => { invUi.q = search.value; draw(); });
  draw();
  return [pageHead("Invitations"), form,
    h("div", { class: "ad-toolbar", role: "search" }, tool("Search invitations", search),
      tool("State", selectOf("i-state", [["all", "Any state"], ["active", "Active"], ["used", "Used up or expired"], ["revoked", "Revoked"]], invUi.state, (v) => { invUi.state = v; draw(); }))),
    count, h("div", { class: "ad-card ad-flush" }, table.el)];
}

/* ---- settings */
const LIMIT_GROUPS = [
  ["Cases", { limit_cases_per_user_day: "Cases per person", limit_cases_global_day: "Cases, everyone together", limit_active_cases_per_user: "Cases in progress per person" }],
  ["Refinements", { limit_refines_per_user_day: "Refinements per person", limit_refines_global_day: "Refinements, everyone together" }],
  ["Learning materials", { limit_materials_per_user_day: "Learning materials per person", limit_materials_global_day: "Learning materials, everyone together" }],
  ["Case Arena", { limit_arena_per_user_day: "Case Arena games per person", limit_arena_global_day: "Case Arena games, everyone together" }],
  ["News scans", { limit_scans_per_user_day: "News scans per person", limit_scans_global_day: "News scans, everyone together" }],
  ["Source reads", { limit_source_reads_per_user_day: "Source reads per person", limit_source_reads_global_day: "Source reads, everyone together" }],
];

async function viewSettings() {
  const { settings } = await api("/settings");
  const select = (id, options, value) => {
    const el = h("select", { id }, options.map(([v, l]) => h("option", { value: v }, l)));
    el.value = value;
    return el;
  };

  /* One section = one form with its own Save button and its own confirmation. */
  const section = (id, title, intro, body, collect) => {
    const status = h("p", { class: "ad-saved", role: "status" });
    const summary = errorSummary();
    const save = h("button", { type: "submit", class: "btn" }, "Save " + title.toLowerCase());
    const form = h("form", {
      class: "ad-card ad-section", id: "sec-" + id, novalidate: true, "aria-labelledby": "sec-" + id + "-h",
      onsubmit: (e) => {
        e.preventDefault();
        status.textContent = "";
        const changes = collect(summary);
        if (!changes) return;
        run(save, async () => {
          await api("/settings", { method: "PATCH", body: changes });
          Object.assign(settings, changes);
          status.replaceChildren(...nodes([icon("check-circle"), `Saved at ${new Date().toLocaleTimeString(undefined, { timeStyle: "short" })}.`]));
          announce(title + " saved.");
          toast(title + " saved.");
        });
      },
    }, h("h2", { id: "sec-" + id + "-h" }, title), intro ? h("p", { class: "muted small" }, intro) : null, summary, body, h("div", { class: "actions" }, save, status));
    return form;
  };

  const registration = select("s-registration", [["invite", "Invitation code needed"], ...(settings.domain_registration_allowed ? [["domain", "Allowed email domains, or an invitation"]] : []), ["open", "Anyone can register"], ["closed", "Closed"]], settings.registration_mode);
  if (!registration.value) registration.value = "invite";  // a saved "domain" mode the server no longer allows
  const domains = h("textarea", { id: "s-domains", rows: 3, placeholder: "university.edu" });
  domains.value = (settings.allowed_email_domains || []).join("\n");
  const regField = field("Who can create an account", registration, "Invitations are the safest choice: Casewright does not verify email addresses.");
  const domField = field("Allowed email domains", domains, "One per line. Used when the choice above allows email domains.");
  const regSection = section("registration", "Registration", "Control how new people get an account.", [regField, domField], (summary) => {
    const list = domains.value.split(/[\s,;]+/).filter(Boolean);
    if (!validate(summary, [[domField, () => (registration.value === "domain" && !list.length ? "Add at least one domain, or choose another way to register." : "")]])) return null;
    return { registration_mode: registration.value, allowed_email_domains: list };
  });

  const demo = select("s-demo", [["auto", "Automatic (demo only while no AI is set up)"], ["on", "On: sample content, no AI calls"], ["off", "Off"]], settings.demo_mode);
  const demoSection = section("demo", "Demo mode", "Demo mode shows sample cases and calls no AI service.", field("Demo mode", demo, "Automatic is right for most setups."), () => ({ demo_mode: demo.value }));

  const [, emailOn] = checkbox("s-email", "", settings.email_enabled);
  emailOn.setAttribute("role", "switch");
  emailOn.className = "ad-switch";
  const emailState = h("span", { class: "ad-switch-state" });
  const emailNote = h("div", { class: "ad-email-note", role: "status" });
  const emailText = () => {
    const on = emailOn.checked;
    emailState.textContent = on ? "On" : "Off";
    emailNote.replaceChildren(...nodes([
      callout(on ? "info" : "warn", on ? "Email is on" : "Email is off",
        on ? "Invitations, temporary passwords and alerts are emailed. If a send fails, the reason is shown when you create an invitation or reset a password, and the link or password is still shown here to pass on by hand."
          : "Nothing is sent. This screen shows invitation links and temporary passwords to pass on by hand, and in-app alerts still work. Switch it off while email is not working."),
      lastEmailError ? callout("danger", "The last email did not send", lastEmailError + ". Check the email service keys on the server, then try again.") : null]));
  };
  emailOn.addEventListener("change", emailText);
  emailText();
  const emailSection = section("email", "Email", "Whether Casewright sends email at all.",
    [h("div", { class: "ad-switch-row" }, emailOn, h("label", { for: "s-email" }, "Send emails (invitations, temporary passwords, alerts)"), emailState), emailNote],
    () => ({ email_enabled: emailOn.checked }));

  const limits = LIMIT_GROUPS.map(([group, items]) => [group, Object.entries(items).map(([key, text]) =>
    [key, field(text, input("s-" + key, { type: "number", min: 0, max: 1000000, required: true, value: settings[key] }))])]);
  const limitsSection = section("limits", "Limits", "Counted over the last 24 hours. 0 blocks the action.",
    limits.map(([group, fields]) => h("fieldset", { class: "ad-fieldset" }, h("legend", null, group), h("div", { class: "row" }, fields.map(([, f]) => f)))),
    (summary) => {
      const checks = limits.flatMap(([, fields]) => fields.map(([, f]) => [f, () => {
        const n = Number(f.control.value);
        return f.control.value !== "" && Number.isInteger(n) && n >= 0 && n <= 1000000 ? "" : "Use a whole number from 0 to 1,000,000.";
      }]));
      if (!validate(summary, checks)) return null;
      const body = {};
      for (const [, fields] of limits) for (const [key, f] of fields) body[key] = Number(f.control.value);
      return body;
    });
  return [pageHead("Settings"), regSection, demoSection, emailSection, limitsSection];
}

/* ---- usage */
// Each chart series has its own shape as well as its own colour, so colour is never the only way to tell them apart.
const SHAPES = ["circle", "square", "triangle", "diamond", "hexagon", "pentagon"];
let usageDays = 7;

async function viewUsage() {
  const u = await api("/usage?days=" + usageDays);
  const days = h("select", { id: "u-days", onchange: (e) => { usageDays = Number(e.target.value); run(null, render); } },
    [1, 7, 30, 90].map((d) => h("option", { value: d }, d === 1 ? "Last 24 hours" : `Last ${d} days`)));
  days.value = String(usageDays);
  const period = usageDays === 1 ? "last-24-hours" : `last-${usageDays}-days`;
  const top = Math.max(1, ...u.by_provider.map((r) => r.calls));
  const rate = (r) => pct(r.errors, r.calls);

  const providerTable = makeTable({
    caption: "AI calls by provider", empty: "No AI calls in this period.", sort: { key: "calls", dir: -1 },
    columns: [
      { key: "name", label: "Provider", sort: (r) => r.name, wrap: true, cell: (r) => r.name },
      { key: "calls", label: "Calls", sort: (r) => r.calls, first: -1, cell: (r) => number(r.calls) },
      { key: "errors", label: "Errors", sort: (r) => r.errors, first: -1, cell: (r) => (r.errors ? badge(`${number(r.errors)} (${rate(r)}%)`, rate(r) >= 20 ? "bad" : "warn") : badge("0", "ok")) },
      { key: "in", label: "Input tokens", sort: (r) => r.input_tokens, first: -1, cell: (r) => number(r.input_tokens) },
      { key: "out", label: "Output tokens", sort: (r) => r.output_tokens, first: -1, cell: (r) => number(r.output_tokens) },
    ],
  });
  providerTable.setRows(u.by_provider);
  const people = makeTable({
    caption: "Actions by person", empty: "No activity in this period.", sort: { key: "case", dir: -1 },
    columns: [
      { key: "who", label: "Person", sort: (r) => r.email || r.user_id || "system", wrap: true, cell: (r) => r.email || r.user_id || "system" },
      ...[["case", "Cases"], ["refine", "Refinements"], ["material", "Materials"], ["scan", "Scans"], ["source_read", "Source reads"]]
        .map(([key, text]) => ({ key, label: text, sort: (r) => r[key] || 0, first: -1, cell: (r) => number(r[key]) })),
    ],
  });
  people.setRows(u.by_user);
  const errors = makeTable({
    caption: "Recent AI errors", empty: "No errors in this period.", sort: { key: "when", dir: -1 },
    columns: [
      { key: "when", label: "When", sort: (r) => r.created_at, first: -1, cell: (r) => when(r.created_at) },
      { key: "provider", label: "Provider", sort: (r) => r.provider, cell: (r) => r.provider },
      { key: "model", label: "Model", wrap: true, cell: (r) => r.model },
      { key: "error", label: "Error", wrap: true, cell: (r) => r.error },
    ],
  });
  errors.setRows(u.recent_errors);

  return [
    pageHead("Usage", h("div", { class: "ad-tool" }, h("label", { for: "u-days" }, "Period"), days)),
    h("section", { class: "ad-card", "aria-labelledby": "ch1" },
      h("div", { class: "ad-cardhead" }, h("h2", { id: "ch1" }, "AI calls by provider"),
        exportButton("Export CSV", `casewright-ai-calls-${period}.csv`, ["Provider", "Calls", "Errors", "Input tokens", "Output tokens"],
          () => u.by_provider.map((r) => [r.name, r.calls, r.errors, r.input_tokens, r.output_tokens]))),
      u.by_provider.length ? h("ul", { class: "ad-chart", "aria-label": "Chart of calls per provider. The table below has the same numbers." }, u.by_provider.map((r, i) =>
        h("li", { class: "series-" + (i % 6 + 1) }, h("span", { class: "ad-chart-name" }, h("span", { class: "ad-swatch" }, icon(SHAPES[i % 6])), r.name),
          h("meter", { class: "series", min: 0, max: top, value: r.calls, "aria-label": `${r.name}: ${number(r.calls)} calls` }, String(r.calls)),
          h("span", { class: "ad-chart-n" }, number(r.calls) + (r.calls === 1 ? " call" : " calls"), r.errors ? ` · ${number(r.errors)} errors` : "")))) : null,
      providerTable.el),
    h("section", { class: "ad-card", "aria-labelledby": "ch2" },
      h("div", { class: "ad-cardhead" }, h("h2", { id: "ch2" }, "Actions by person"),
        exportButton("Export CSV", `casewright-actions-by-person-${period}.csv`, ["Person", "Cases", "Refinements", "Materials", "Scans", "Source reads"],
          () => u.by_user.map((r) => [r.email || r.user_id || "system", r.case, r.refine, r.material, r.scan, r.source_read]))),
      people.el),
    h("section", { class: "ad-card", "aria-labelledby": "ch3" },
      h("div", { class: "ad-cardhead" }, h("h2", { id: "ch3" }, "Recent AI errors"),
        exportButton("Export CSV", `casewright-ai-errors-${period}.csv`, ["When", "Provider", "Model", "Error"],
          () => u.recent_errors.map((r) => [whenLong(r.created_at), r.provider, r.model, r.error]))),
      errors.el),
  ];
}

/* ---- audit log */
const auditUi = { action: "all", who: "", from: "", to: "" };

async function viewAudit() {
  const PAGE = 100;
  let entries = [];
  let more = false;
  const count = h("p", { class: "ad-count", role: "status" });
  const moreBox = h("div", { class: "actions" });
  const details = (e) => Object.entries(e.detail || {}).map(([k, v]) => `${k}: ${typeof v === "object" ? JSON.stringify(v) : v}`).join(", ");
  const table = makeTable({
    caption: "Audit log", empty: "No entries match these filters.", sort: { key: "when", dir: -1 },
    columns: [
      { key: "when", label: "When", sort: (e) => e.created_at, first: -1, cell: (e) => h("time", { datetime: new Date(e.created_at * 1000).toISOString() }, whenLong(e.created_at)) },
      { key: "who", label: "Who", sort: (e) => e.actor_email, wrap: true, cell: (e) => e.actor_email },
      { key: "action", label: "Action", sort: (e) => e.action, cell: (e) => h("span", { class: "ad-mono" }, e.action) },
      { key: "target", label: "Target", wrap: true, cell: (e) => e.target },
      { key: "detail", label: "Details", wrap: true, cell: (e) => details(e) },
      { key: "ip", label: "Address", cell: (e) => e.ip },
    ],
  });
  const actionSelect = h("select", { id: "a-action" });
  const filtered = () => {
    const q = auditUi.who.trim().toLowerCase();
    const from = auditUi.from ? new Date(auditUi.from + "T00:00:00").getTime() / 1000 : 0;
    const to = auditUi.to ? new Date(auditUi.to + "T23:59:59").getTime() / 1000 : Infinity;
    return entries.filter((e) => (auditUi.action === "all" || e.action === auditUi.action) && (!q || String(e.actor_email || "").toLowerCase().includes(q)) && e.created_at >= from && e.created_at <= to);
  };
  const draw = () => {
    const actions = [...new Set(entries.map((e) => e.action))].sort();
    actionSelect.replaceChildren(h("option", { value: "all" }, "Any action"), ...actions.map((a) => h("option", { value: a }, a)));
    actionSelect.value = actions.includes(auditUi.action) ? auditUi.action : "all";
    const list = filtered();
    table.setRows(list);
    count.textContent = `Showing ${list.length} of ${entries.length} loaded entries${more ? " (older ones are available)" : ""}.`;
    moreBox.replaceChildren(...nodes([more ? button("Show older", load, "ghost small") : null]));
  };
  const load = async () => {
    const before = entries.length ? "&before_id=" + entries[entries.length - 1].id : "";
    const page = (await api(`/audit?limit=${PAGE}${before}`)).entries;
    entries = entries.concat(page);
    more = page.length === PAGE;
    draw();
  };
  await load();
  actionSelect.addEventListener("change", () => { auditUi.action = actionSelect.value; draw(); });
  const who = h("input", { id: "a-who", type: "search", placeholder: "Email address", autocomplete: "off", value: auditUi.who });
  who.addEventListener("input", () => { auditUi.who = who.value; draw(); });
  const date = (id, key) => {
    const el = h("input", { id, type: "date", value: auditUi[key] });
    el.addEventListener("change", () => { auditUi[key] = el.value; draw(); });
    return el;
  };
  return [
    pageHead("Audit log", exportButton("Export CSV", "casewright-audit-log.csv", ["When", "Who", "Action", "Target", "Details", "Address"],
      () => filtered().map((e) => [whenLong(e.created_at), e.actor_email, e.action, e.target, details(e), e.ip]))),
    h("div", { class: "ad-toolbar", role: "search" }, tool("Person", who), tool("Action", actionSelect), tool("From", date("a-from", "from")), tool("To", date("a-to", "to"))),
    count, h("div", { class: "ad-card ad-flush" }, table.el), moreBox,
  ];
}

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
