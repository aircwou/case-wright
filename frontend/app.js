/* Casewright front end: a small hash-routed single-page app, no build step. */
"use strict";

const $ = (s, el = document) => el.querySelector(s);
const $$ = (s, el = document) => [...el.querySelectorAll(s)];
const app = $("#app");
const state = { me: null, mePending: null, status: null, wizard: null, poll: null, nav: 0, hash: "" };

// At most one refresh is ever waiting. state.nav changes on every navigation, so late replies are ignored.
function stopPoll() { clearTimeout(state.poll); state.poll = null; }
function schedulePoll(fn, ms) { stopPoll(); state.poll = setTimeout(fn, ms); }
const safeUrl = (u) => (/^https?:\/\//i.test(String(u ?? "")) ? String(u) : "");

const esc = (s) => String(s ?? "").replace(/[&<>"']/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c]));
const when = (t) => { if (!t) return ""; const d = new Date(t * 1000); return d.toLocaleDateString(undefined, { day: "numeric", month: "short", year: "numeric" }) + ", " + d.toLocaleTimeString(undefined, { hour: "2-digit", minute: "2-digit" }); };

// The server writes the time of the next try in UTC; every other time here is local.
function localTimes(text) {
  return String(text ?? "").replace(/(\d\d):(\d\d) UTC on (\d\d) ([A-Z][a-z]{2})/g, (all, h, m, day, mon) => {
    const month = "JanFebMarAprMayJunJulAugSepOctNovDec".indexOf(mon) / 3;
    if (!Number.isInteger(month) || month < 0) return all;
    const now = new Date(), d = new Date(Date.UTC(now.getUTCFullYear(), month, +day, +h, +m));
    if (now - d > 180 * 864e5) d.setUTCFullYear(d.getUTCFullYear() + 1); // written in December for January
    return d.toLocaleTimeString(undefined, { hour: "2-digit", minute: "2-digit" }) + " on " + d.toLocaleDateString(undefined, { day: "numeric", month: "short" });
  });
}

function toast(msg, err = false) {
  const t = $("#toast"); t.textContent = msg; t.className = "show" + (err ? " err" : "");
  clearTimeout(t._h); t._h = setTimeout(() => (t.className = ""), err ? 6000 : 3000);
}

function errorMessage(status, data, retryAfter) {
  let msg = data && data.detail;
  if (Array.isArray(msg)) msg = msg.map((d) => { const f = (d.loc || []).slice(-1)[0]; return (typeof f === "string" && f !== "body" ? f.replace(/_/g, " ") + ": " : "") + d.msg; }).join(". ");
  if (msg) return msg;
  if (status === 429) {
    const s = Number(retryAfter);
    return "Too many requests. " + (s > 0 ? `Please try again in about ${s < 120 ? Math.ceil(s) + " seconds" : s < 7200 ? Math.ceil(s / 60) + " minutes" : Math.ceil(s / 3600) + " hours"}.` : "Please wait a little and try again.");
  }
  if (status === 413) return "That is too large to send. Use a smaller file or shorter text.";
  if (status >= 502 && status <= 504) return "The server isn't ready. It may be starting up: wait a minute and try again.";
  return "Something went wrong.";
}

async function api(path, opts = {}) {
  const o = { credentials: "same-origin", ...opts };
  if (o.json !== undefined) { o.body = JSON.stringify(o.json); o.headers = { "Content-Type": "application/json" }; delete o.json; }
  let r;
  try { r = await fetch(path, o); }
  catch { throw new Error("Couldn't reach the server. Check your connection; if the server is starting up, wait a minute and try again."); }
  if (r.status === 401 && !/^\/api\/auth\/(login|register)$/.test(path)) { state.me = null; if (!location.hash.startsWith("#/login")) state.next = location.hash; location.hash = "#/login"; throw new Error("Please sign in."); }
  const ct = r.headers.get("content-type") || "";
  const data = ct.includes("json") ? await r.json().catch(() => null) : await r.text();
  if (!r.ok) {
    const msg = errorMessage(r.status, data, r.headers.get("retry-after"));
    if (r.status === 403 && /change your password/i.test(msg)) {
      if (state.me) state.me.must_change_password = true;
      if (location.hash === "#/settings") router(); else location.hash = "#/settings";
    }
    throw new Error(msg);
  }
  return data;
}

async function loadStatus() { state.status = await api("/api/status").catch(() => state.status || {}); }

function busy(btn, on, label) {
  if (!btn) return;
  if (on) { btn._label = btn.innerHTML; btn.disabled = true; btn.innerHTML = `<span class="spinner"></span> ${label || "Working…"}`; }
  else { btn.disabled = false; btn.innerHTML = btn._label || btn.innerHTML; }
}

// While a dialog is open the page behind it is inert, so Tab stays inside; closing returns focus.
let modalFrom = null;
const behindModal = (on) => $$("body > :not(#modal):not(#toast)").forEach((el) => (el.inert = on));
function modal(html) {
  if ($("#modal").hidden) modalFrom = document.activeElement;
  $("#modalCard").innerHTML = html; $("#modal").hidden = false; behindModal(true);
  const title = $("#modalCard h2, #modalCard h3"); // the dialog is named by its first heading
  if (title) { title.id ||= "modalTitle"; $("#modalCard").setAttribute?.("aria-labelledby", title.id); }
  $("#modalCard").focus();
  return $("#modalCard");
}
function closeModal() { $("#modal").hidden = true; behindModal(false); modalFrom?.focus?.(); modalFrom = null; }
// A stray click outside must not throw away a half-filled form.
$("#modal").addEventListener("click", (e) => { if ((e.target.id === "modal" && !$("#modal input[type=text]:not([readonly])")) || e.target.closest("[data-close]")) closeModal(); });
document.addEventListener("keydown", (e) => { if (e.key === "Escape" && modalFrom) closeModal(); });
// Closed sections print as empty.
window.addEventListener("beforeprint", () => $$("#app details").forEach((d) => (d.open = true)));
window.addEventListener("unhandledrejection", (e) => { e.preventDefault(); toast(e.reason?.message || "Something went wrong.", true); });

// Shown wherever the professor is about to send material to be processed.
function aiNotice() {
  const s = state.status || {};
  if (s.demo_mode) return `<div class="privacy-note no-print">Demo mode: your material is not sent to an AI service, and the results are samples.</div>`;
  const names = s.providers || [];
  const gemini = names.some((n) => /gemini|google/i.test(n));
  return `<div class="privacy-note no-print"><b>Before you send anything:</b> your material is sent to ${names.length ? `these AI services: <b>${names.map(esc).join(", ")}</b>` : "the AI service set up by your administrator"}, which handle it under their own terms. Do not include confidential or personal data.
    ${gemini ? "Google's terms for the unpaid Gemini API say not to submit sensitive, confidential or personal information, and allow only paid services in apps offered to users in the European Economic Area, Switzerland or the United Kingdom. " : ""}AI can make mistakes: review everything before you teach it. <a href="#/privacy" target="_blank">Privacy notice</a></div>`;
}

/* ------------------------------------------------------------------ options */
const OPTS = {
  industry: ["Retail", "E-commerce", "FMCG / Consumer goods", "Banking & Financial services", "Insurance", "Fintech", "Technology & Software", "Telecom", "Healthcare & Pharma", "Automotive", "Manufacturing", "Energy & Utilities", "Infrastructure & Real estate", "Media & Entertainment", "Education", "Hospitality & Travel", "Aviation", "Agriculture & Food", "Logistics", "Public sector / Government", "Non-profit / Social enterprise"],
  function: ["Strategy", "Marketing", "Finance", "Accounting", "Operations & Supply chain", "Human resources", "Information systems & Analytics", "Entrepreneurship", "Leadership & Organisational behaviour", "Business ethics & Sustainability", "International business"],
  role: ["CEO / Managing Director", "Founder", "CFO", "CMO / Head of Marketing", "COO", "CHRO / Head of HR", "CTO / CIO", "Business unit head", "Product manager", "Brand manager", "Plant manager", "Regional sales manager", "Board member", "Public official"],
  maturity: ["Start-up", "Growth / Scale-up", "Established", "Mature incumbent", "Turnaround / Crisis", "Family business", "State-owned enterprise"],
  geography: ["India", "United States", "United Kingdom", "Europe", "Southeast Asia", "Middle East", "Africa", "Latin America", "China", "Global"],
};

/* ------------------------------------------------------------------ small shared helpers */
// An icon from the sprite (icons.svg). Decorative: the words next to it carry the meaning.
const icon = (name, cls = "") => `<svg class="icon${cls ? " " + cls : ""}" aria-hidden="true"><use href="/static/icons.svg#i-${name}"/></svg>`;
// ui.js may not be loaded (tests, or a failed script): everything that needs it has a plain fallback.
const ui = () => (typeof UI !== "undefined" ? UI : null);
const announce = (msg) => { try { ui()?.announce?.(msg); } catch { /* the page still works without it */ } };
// Small things kept in this browser only. Storage can be blocked or full, so every call is safe to ignore.
const store = {
  get(k) { try { return JSON.parse(localStorage.getItem("cw:" + k)); } catch { return null; } },
  set(k, v) { try { localStorage.setItem("cw:" + k, JSON.stringify(v)); return true; } catch { return false; } },
  del(k) { try { localStorage.removeItem("cw:" + k); } catch { /* ignore */ } },
};
// Ask before something is lost. Uses the shared dialog when it is there, the browser's own box otherwise.
async function ask(message, { title = "Are you sure?", confirmLabel = "Delete", danger = true } = {}) {
  const u = ui();
  if (u?.confirm) return !!(await u.confirm({ title, body: message, confirmLabel, cancelLabel: "Keep it", danger }));
  return typeof confirm === "function" ? confirm(message) : false;
}

// The page heading, the same on every screen. Callers escape what they pass in.
// crumbs: [[label, href], ...] shows where the page sits; the last entry is the page itself.
const hero = (title, { before = "", sub = "", after = "", crumbs = null } = {}) => {
  const trail = crumbs ? `<nav aria-label="Breadcrumb"><ol class="crumbs">${crumbs.map(([label, href], i) =>
    `<li>${i < crumbs.length - 1 ? `<a href="${esc(href)}">${esc(label)}</a>` : `<span aria-current="page">${esc(label)}</span>`}</li>`).join("")}</ol></nav>` : "";
  return `<header class="page-hero no-print">${trail}${before}<h1>${title}</h1>${sub ? `<p>${sub}</p>` : ""}${after}</header>`;
};

/* ------------------------------------------------------------------ router */
const routes = [
  [/^#\/login$/, viewLogin, true], [/^#\/register(?:\/([^/]+))?$/, viewRegister, true], [/^#\/s\/([^/]+)(?:\/(\w+))?$/, viewShared, true],
  [/^#\/privacy$/, viewPrivacy, true],
  // Case Arena: students and the classroom projector have no account, so these are public.
  [/^#\/arena\/(\w+)\/screen\?k=(\w+)$/, (id, k) => Arena.viewScreen(id, k), true], [/^#\/play(?:\/(\w*))?$/, (code) => Arena.viewPlay(code), true],
  // Live quiz: players and the projector have no account. Listed before the case routes, which would match #/case/ID/quiz.
  [/^#\/quiz\/(\w+)\/screen\?k=(\w+)$/, (id, k) => Quiz.viewScreen(id, k), true], [/^#\/quiz-play(?:\/(\d*))?$/, (code) => Quiz.viewPlay(code), true],
  [/^#\/quiz$/, () => Quiz.viewList()], [/^#\/case\/(\w+)\/quiz$/, (id) => Quiz.viewSetup(id)], [/^#\/quiz\/(\w+)\/edit$/, (id) => Quiz.viewEdit(id)], [/^#\/quiz\/(\w+)$/, (id) => Quiz.viewHost(id)],
  [/^#\/arena$/, () => Arena.viewGames()], [/^#\/arena\/(\w+)\/rankings$/, (id) => Arena.viewRankings(id)],
  [/^#\/case\/(\w+)\/arena$/, (id) => Arena.viewSetup(id)], [/^#\/arena\/(\w+)$/, (id) => Arena.viewHost(id)],
  [/^#\/?$/, viewHome], [/^#\/new$/, viewNew], [/^#\/cases$/, viewCases], [/^#\/case\/(\w+)(?:\/(\w+))?$/, viewCase],
  [/^#\/materials(?:\/([\w]+))?$/, (id) => viewMaterials(id)], [/^#\/monitor$/, viewMonitor], [/^#\/inbox$/, viewInbox], [/^#\/settings$/, viewSettings],
  [/^#\/help(?:\/([\w-]+))?$/, viewHelp],
  [/^#\/styleguide$/, () => window.Styleguide?.view(), true],
];

// innerText is empty inside a closed <details>, so open them while reading: otherwise saving would blank those fields.
function editedFields() {
  const closed = $$("#pane details:not([open])");
  closed.forEach((d) => (d.open = true));
  const fields = $$("#pane [data-path]").map((el) => [el.dataset.path, el.innerText]);
  closed.forEach((d) => (d.open = false));
  return fields;
}

// Hand edits live only in the page until saved, so ask before anything replaces them.
const editedText = () => editedFields().map(([, text]) => text).join("\u0000");
const unsaved = () => !!state.editing && editedText() !== state.before;
function discardEdits(question = "Leave without saving your edits?") {
  if (unsaved() && !confirm(question)) return false;
  state.editing = false;
  return true;
}

async function router() {
  state.editing = false;
  state.hash = location.hash;
  stopPoll();
  const nav = ++state.nav;
  const h = location.hash || "#/";
  closeModal();
  document.title = "Casewright";
  if (!state.status) {
    // First load: ask who is signed in while the status loads, rather than one after the other.
    // Only for pages that need a sign-in: a failed answer sends the visitor to the sign-in page.
    const first = routes.find(([re]) => re.test(h));
    if (first && !first[2] && !state.me) { state.mePending = api("/api/me"); state.mePending.catch(() => {}); }
    await loadStatus();
  }
  for (const [re, fn, isPublic] of routes) {
    const m = h.match(re);
    if (!m) continue;
    if (!isPublic && !state.me) {
      const pending = state.mePending; state.mePending = null;
      try { state.me = await (pending || api("/api/me")); }
      catch (e) { if (location.hash !== "#/login") app.innerHTML = `${hero("Sorry, that didn't work")}<div class="card"><p>${esc(e.message)}</p></div>`; return; }
    }
    if (nav !== state.nav) return;
    const locked = !!state.me?.must_change_password;
    if (locked && !isPublic && fn !== viewSettings) { location.hash = "#/settings"; return; }
    const bare = h.startsWith("#/s/") || h.startsWith("#/play") || h.startsWith("#/quiz-play") || /^#\/(arena|quiz)\/\w+\/screen/.test(h); // student and projector pages
    // Sidebar, bell, account menu and bottom bar all live in theme.js; here we only say where we are.
    window.Shell?.update({ hash: h, me: state.me, bare, locked });
    $("#demoBanner").hidden = !state.status.demo_mode || !state.me || bare;
    if (state.me) updateUnread();
    state.homeSig = null; // a fresh visit always draws the home page, a refresh only when something changed
    window.scrollTo(0, 0);
    try { await fn(...m.slice(1)); } catch (e) { app.innerHTML = `${hero("Sorry, that didn't work")}<div class="card"><p>${esc(e.message)}</p><a class="btn" href="#/">Go home</a></div>`; }
    // Tell screen-reader users the page changed: new title, focus on the page heading.
    const h1 = app.querySelector?.("h1");
    const title = h1 ? h1.textContent.trim() : "";
    document.title = title ? title + " · Casewright" : "Casewright";
    if (h1?.focus) { h1.setAttribute("tabindex", "-1"); h1.focus({ preventScroll: true }); } else app.focus({ preventScroll: true });
    if (title) announce(title);
    return;
  }
  location.hash = "#/";
}
window.addEventListener("hashchange", () => {
  if (!unsaved()) { state.editing = false; return router(); }
  // Back button or typed address with edits not saved: stay (pushing undoes the Back), ask, then go on if the answer is yes.
  const to = location.hash;
  history.pushState(null, "", state.hash);
  leaveEdits().then((ok) => { if (ok) location.hash = to; });
});
window.addEventListener("beforeunload", (e) => { if (unsaved()) { e.preventDefault(); e.returnValue = ""; } });
// Links ask before the address changes. A link to the page already shown changes no address, so redraw it here
// (New case during the wizard).
document.addEventListener("click", (e) => {
  const a = e.target.closest?.('a[href^="#/"]');
  if (!a || a.target || e.defaultPrevented || e.button || e.ctrlKey || e.metaKey || e.shiftKey) return;
  const same = a.getAttribute("href") === location.hash;
  if (!unsaved()) { if (same) { e.preventDefault(); state.editing = false; router(); } return; }
  e.preventDefault(); // edits not saved: ask first, then follow the link
  leaveEdits().then((ok) => { if (ok) { if (same) router(); else location.hash = a.getAttribute("href"); } });
});
$("#skip").onclick = () => { const h1 = app.querySelector?.("h1"); (h1?.focus ? h1 : app).focus(); };
// Sign out lives in the account menu (theme.js opens it); one handler for the whole page.
document.addEventListener("click", async (e) => {
  const out = e.target.closest?.("#logout");
  if (!out) return;
  e.preventDefault();
  if (!(await leaveEdits())) return;
  const id = state.me?.id;
  await api("/api/auth/logout", { method: "POST" }).catch(() => {});
  if (id) store.del("draft:" + id); // the next person at a shared computer must not see this draft
  state.me = null; state.wizard = null; location.hash = "#/login";
});

async function updateUnread() {
  try { const me = await api("/api/me"); if (!state.me) return; state.me = me; window.Shell?.setUnread(me.unread); } catch { /* the bell keeps its last count */ }
}

// The bell's popover: the latest few messages, loaded when it opens. The whole list is on the Inbox page.
async function loadBell() {
  const list = $("#bellList");
  list.innerHTML = `<li class="pop-empty" role="status">Loading…</li>`;
  try {
    const ns = (await api("/api/notifications")).slice(0, 5);
    list.innerHTML = ns.length ? ns.map((n) => `<li><a class="pop-item ${n.read ? "" : "unread"}" href="${esc(String(n.link || "").startsWith("#/") ? n.link : "#/inbox")}"><b>${esc(n.subject)}</b><span class="small">${when(n.created_at)}</span></a></li>`).join("")
      : `<li class="pop-empty">No messages yet. A note appears here when a case is ready or new case ideas are found.</li>`;
  } catch (e) { list.innerHTML = `<li class="pop-empty">${esc(e.message)}</li>`; }
}
window.Shell?.init({ onBell: loadBell });

/* ------------------------------------------------------------------ forms: inline validation, password field */
// The message sits under the field and the field points at it, so a screen reader reads both together.
const errSlot = (id) => `<div class="field-error" id="${id}-err"></div>`;
function setErr(id, msg) {
  const el = $("#" + id), slot = $("#" + id + "-err");
  if (!el || !slot) return;
  slot.innerHTML = msg ? `${icon("alert-circle")}<span>${esc(msg)}</span>` : "";
  if (msg) el.setAttribute?.("aria-invalid", "true"); else el.removeAttribute?.("aria-invalid");
}
// rules: [[fieldId, (value) => "message" or ""], ...]. Marks every field, lists the problems in a summary and moves focus there.
function validateForm(rules, sumId = "errsum") {
  const errs = [];
  for (const [id, test] of rules) {
    const el = $("#" + id);
    const msg = el ? test(typeof el.value === "string" ? el.value.trim() : el.value) : "";
    setErr(id, msg);
    if (msg) errs.push([id, msg]);
  }
  const sum = $("#" + sumId);
  if (sum) {
    sum.hidden = !errs.length;
    sum.innerHTML = errs.length ? `${icon("alert-circle")}<div><b>${errs.length === 1 ? "Fix this to continue" : `Fix these ${errs.length} things to continue`}</b><ul>${errs.map(([id, m]) => `<li><button type="button" class="link" data-focus="${id}">${esc(m)}</button></li>`).join("")}</ul></div>` : "";
    if (errs.length) sum.focus?.();
  } else if (errs.length) $("#" + errs[0][0])?.focus?.();
  return !errs.length;
}
const errSummary = () => `<div class="callout danger" id="errsum" role="alert" tabindex="-1" hidden></div>`;
// A problem from the server (wrong password, address already used, and so on).
function formError(msg, id = "fe") {
  const el = $("#" + id);
  if (!el) return toast(msg, true);
  el.hidden = !msg;
  el.innerHTML = msg ? `${icon("alert-circle")}<div>${esc(msg)}</div>` : "";
  if (msg) el.focus?.();
}
const formErrorBox = () => `<div class="callout danger" id="fe" role="alert" tabindex="-1" hidden></div>`;
const mailish = (v) => /^[^\s@]+@[^\s@]+\.[^\s@]+$/.test(v);
// Password with a show/hide button (one delegated handler below).
function pwField(id, label, { auto = "current-password", hint = "", min = 0 } = {}) {
  return `<div class="field"><label for="${id}">${label}${hint ? ` <span class="hint">${hint}</span>` : ""}</label>
    <div class="pw"><input id="${id}" type="password" maxlength="200" autocomplete="${auto}" ${min ? `minlength="${min}"` : ""} aria-describedby="${id}-err"><button type="button" class="pw-toggle" data-pw="${id}" aria-pressed="false" aria-label="Show password">${icon("eye")}</button></div>${errSlot(id)}</div>`;
}
document.addEventListener("click", (e) => {
  const t = e.target.closest?.("[data-pw]");
  if (t) {
    const input = $("#" + t.dataset.pw), show = input.type === "password";
    input.type = show ? "text" : "password";
    t.setAttribute("aria-pressed", String(show)); t.setAttribute("aria-label", show ? "Hide password" : "Show password");
    t.innerHTML = icon(show ? "eye-off" : "eye");
    return;
  }
  const f = e.target.closest?.("[data-focus]");
  if (f) $("#" + f.dataset.focus)?.focus?.();
});

/* ------------------------------------------------------------------ auth */
// Two columns on a laptop: what Casewright does, and the form. One column on a phone.
function authShell(form) {
  return `<div class="panel-wrap landing"><div class="auth">
    <section class="auth-brand" aria-label="About Casewright">
      <div class="brand"><span class="logo" aria-hidden="true">C</span> Casewright</div>
      <p class="auth-title">Teaching cases from today's news, in minutes.</p>
      <ul class="auth-points">
        <li>${icon("file-text")}<span>Turn an article, a file or your own idea into a full case with a teaching note.</span></li>
        <li>${icon("trophy")}<span>Run the case live in class with Case Arena.</span></li>
        <li>${icon("lightbulb")}<span>Get new case ideas from the news, sent to you.</span></li>
      </ul>
    </section>
    <div class="auth-form card"><div class="brand auth-mini"><span class="logo" aria-hidden="true">C</span> Casewright</div>${form}
      <p class="muted small auth-note"><a href="/welcome">What is Casewright?</a></p></div></div></div>`;
}

function viewLogin() {
  app.innerHTML = authShell(`<h1>Sign in</h1>
    <form id="f" novalidate>${errSummary()}${formErrorBox()}
    <div class="field"><label for="em">Email</label><input id="em" type="email" autocomplete="email" autocapitalize="none" spellcheck="false" aria-describedby="em-err">${errSlot("em")}</div>
    ${pwField("pw", "Password")}
    <button class="btn block">Sign in</button></form>
    <p class="muted small auth-note">Forgot your password? Ask your administrator for a temporary one.</p>
    ${state.status.registration === "closed" ? `<p class="muted auth-note">New accounts are not open. Ask your administrator.</p>` : `<p class="muted auth-note">New here? <a href="#/register">Create an account</a></p>`}`);
  $("#f").onsubmit = async (e) => {
    e.preventDefault(); formError("");
    if (!validateForm([["em", (v) => (!v ? "Enter your email address." : !mailish(v) ? "Enter an email address like name@university.edu." : "")], ["pw", (v) => (v ? "" : "Enter your password.")]])) return;
    const b = $("#f button.btn"); busy(b, true, "Signing in…");
    try { await api("/api/auth/login", { method: "POST", json: { email: $("#em").value.trim(), password: $("#pw").value } }); state.me = null; location.hash = state.next || "#/"; state.next = null; }
    catch (err) { formError(err.message); busy(b, false); }
  };
}

async function viewRegister(code) {
  const nav = state.nav;
  await loadStatus();
  if (nav !== state.nav) return;
  const mode = state.status.registration || "open";
  let invite = "";
  try { invite = decodeURIComponent(code || ""); } catch { /* a broken link: leave the code empty */ }
  if (mode === "closed") {
    app.innerHTML = authShell(`<h1>Registration is closed</h1><p>New accounts can't be created at the moment. Ask your administrator to add you.</p>
      <p><a class="btn ghost" href="#/login">Back to sign in</a></p>`);
    return;
  }
  const askInvite = mode === "invite" || mode === "domain" || !!invite;
  app.innerHTML = authShell(`<h1>Create your account</h1>
    <form id="f" novalidate>${errSummary()}${formErrorBox()}${askInvite ? `<div class="field"><label for="iv">Invitation code <span class="hint">${mode === "domain" ? "(not needed if your institution's email address is approved)" : "(from your administrator)"}</span></label><input id="iv" type="text" maxlength="200" autocomplete="off" value="${esc(invite)}" aria-describedby="iv-err">${errSlot("iv")}</div>` : ""}
    <div class="field"><label for="nm">Your name</label><input id="nm" type="text" maxlength="120" placeholder="Prof. A. Sharma" autocomplete="name" aria-describedby="nm-err">${errSlot("nm")}</div>
    <div class="field"><label for="in">Institution <span class="hint">(optional)</span></label><input id="in" type="text" maxlength="200" autocomplete="organization"></div>
    <div class="field"><label for="em">Email</label><input id="em" type="email" maxlength="200" autocomplete="email" autocapitalize="none" spellcheck="false" aria-describedby="em-err">${errSlot("em")}</div>
    ${pwField("pw", "Password", { auto: "new-password", hint: "(at least 8 characters, not a common one)", min: 8 })}
    <button class="btn block">Create account</button></form>
    <p class="muted small auth-note">See the <a href="#/privacy" target="_blank">privacy notice</a> for what is stored and who receives it.</p>
    <p class="muted auth-note">Already registered? <a href="#/login">Sign in</a></p>`);
  $("#f").onsubmit = async (e) => {
    e.preventDefault(); formError("");
    const rules = [["nm", (v) => (v ? "" : "Enter your name.")], ["em", (v) => (!v ? "Enter your email address." : !mailish(v) ? "Enter an email address like name@university.edu." : "")],
      ["pw", (v) => (v.length < 8 ? "Choose a password of at least 8 characters." : "")]];
    if (mode === "invite") rules.unshift(["iv", (v) => (v ? "" : "Enter the invitation code from your administrator.")]);
    if (!validateForm(rules)) return;
    const b = $("#f button.btn"); busy(b, true, "Creating…");
    const body = { name: $("#nm").value.trim(), institution: $("#in").value, email: $("#em").value.trim(), password: $("#pw").value };
    if (askInvite) body.invite_code = $("#iv").value.trim();
    try {
      await api("/api/auth/register", { method: "POST", json: body });
      state.me = null; location.hash = "#/"; setTimeout(() => toast("Welcome to Casewright!"), 300);
    } catch (err) { formError(err.message); busy(b, false); }
  };
}

/* ------------------------------------------------------------------ home */
// A fit score as a labelled meter: the number is always written out, never only a bar or a colour.
const meter = (label, value, what = "") => {
  const v = Math.max(0, Math.min(100, Math.round(Number(value) || 0)));
  return `<span class="meter-wrap"><span class="meter-text">${esc(label)} <b class="tnum">${v}/100</b></span><span class="meter" role="meter" aria-valuemin="0" aria-valuemax="100" aria-valuenow="${v}" aria-label="${esc(label)} ${v} out of 100${what ? ", " + esc(what) : ""}"><span class="meter-fill${v >= 75 ? " hi" : ""}" style="width:${v}%"></span></span></span>`;
};

const GAME_LABEL = { live: "Playing now", lobby: "Open: students can join", setup: "Ready to review" };

async function viewHome() {
  const nav = state.nav, uid = state.me.id;
  const hideList = !!store.get("checklist:" + uid);
  // The Arena list is a bonus: if it fails the section is simply left out.
  const [cases, events, games] = await Promise.all([api("/api/cases"), api("/api/events?status=new"), api("/api/arena/sessions").catch(() => null)]);
  if (!hideList && state.watchCount == null) state.watchCount = (await api("/api/watchlists").catch(() => [])).length;
  if (nav !== state.nav) return;
  const first = state.me.name.split(" ").filter((w) => !/^(prof|dr|mr|ms|mrs)\.?$/i.test(w))[0] || state.me.name;
  const doing = cases.filter((c) => c.status === "running" || c.status === "queued" || c.status === "failed").slice(0, 3);
  const today = (games || []).filter((g) => g.status === "live" || g.status === "lobby" || g.status === "setup").slice(0, 3);
  const top = [...events].sort((a, b) => (b.score || 0) - (a.score || 0)).slice(0, 3);
  const tasks = [
    ["Create your first case", "Paste a news link or upload a file.", "#/new", "Create a case", cases.length > 0],
    ["Try Case Arena", "Turn a finished case into a live class game.", "#/arena", "Open Case Arena", !!(games && games.length) || !!store.get("seen:arena")],
    ["Choose topics for case ideas", "Tell Casewright which industries you teach.", "#/monitor", "Set up topics", (state.watchCount || 0) > 0],
  ];
  const showList = !hideList && !tasks.every((t) => t[4]);
  if (!hideList && !showList) store.set("checklist:" + uid, true);

  const sig = JSON.stringify([first, cases.map((c) => [c.id, c.title, c.status, c.progress, c.stage, c.notice, c.updated_at]), top.map((e) => [e.id, e.score]), today.map((g) => [g.id, g.status, g.players]), games === null, showList, tasks.map((t) => t[4])]);
  if (sig !== state.homeSig) {
    state.homeSig = sig;
    app.innerHTML = `${hero(`Hello, ${esc(first)}`, { sub: "Pick up where you left off, or start something new.", after: `<div class="hero-actions"><a class="btn" href="#/new">${icon("plus")} New case</a></div>` })}
      ${showList ? `<section class="card checklist" aria-labelledby="h-start"><div class="case-head"><h2 id="h-start">Get started</h2><button type="button" class="btn quiet small" id="hideList">Hide this</button></div>
        <ol class="checklist-items">${tasks.map(([t, d, href, cta, done]) => `<li class="${done ? "done" : ""}">${icon(done ? "check-circle" : "circle")}<div><b>${t}</b>${done ? `<span class="sr-only"> (done)</span>` : ""}<div class="small muted">${d}</div></div>${done ? "" : `<a class="btn ghost small" href="${href}">${cta}</a>`}</li>`).join("")}</ol></section>` : ""}
      ${doing.length ? `<section class="home-sec" aria-labelledby="h-cont"><h2 id="h-cont">Continue</h2><div class="cont-grid">${doing.map(continueCard).join("")}</div></section>` : ""}
      <div class="home-grid">
        ${games === null ? "" : `<section class="card" aria-labelledby="h-class"><div class="case-head"><h2 id="h-class">Today in class</h2><a href="#/arena">All games</a></div>
          ${today.length ? `<ul class="plain-list">${today.map((g) => `<li><div><a href="#/arena/${g.id}"><b>${esc(g.case_title || g.title)}</b></a><div class="small muted">${g.status === "lobby" || g.status === "live" ? `<span class="live-dot" aria-hidden="true"></span> ` : ""}${GAME_LABEL[g.status]}${g.status === "live" || g.status === "lobby" ? ` · code <b>${esc(g.code)}</b> · ${g.players} joined` : ""}</div></div>
            <a class="btn ghost small" href="#/arena/${g.id}">${g.status === "setup" ? "Review and open" : "Open"}</a></li>`).join("")}</ul>`
            : `<p class="muted">No game is open right now. Open a finished case and choose <b>Run in Arena</b> to start one.</p>`}</section>`}
        <section class="card" aria-labelledby="h-ideas"><div class="case-head"><h2 id="h-ideas">New case ideas</h2><a href="#/monitor">${top.length ? "See all " + events.length : "Set up"}</a></div>
          ${top.length ? `<ul class="plain-list">${top.map((e) => `<li><div><a href="#/monitor"><b>${esc(e.title)}</b></a><div class="small muted">${esc(e.source || "")}</div>${meter("Fit", e.score)}</div>
            <button type="button" class="btn ghost small" data-draft="${esc(e.id)}">Write this case</button></li>`).join("")}</ul>`
            : `<p class="muted">No new ideas yet. Tell Casewright which topics you teach and it checks the news for you every ${state.status.scan_hours || 6} hours.</p>`}</section>
      </div>
      <section class="card" aria-labelledby="h-recent"><div class="case-head"><h2 id="h-recent">Recent cases</h2><a href="#/cases">View all</a></div>
        ${cases.length ? cases.slice(0, 5).map((c) => caseRow(c)).join("") : `<div class="empty">${icon("file-text")}<h3>No cases yet</h3><p>Write your first case from a news link, a file or your own idea. It takes a few minutes.</p><a class="btn" href="#/new">Create your first case</a><a href="#/help/quick-start">Read the 3-minute guide</a></div>`}
      </section>`;
    const hide = $("#hideList");
    if (hide) hide.onclick = () => { store.set("checklist:" + uid, true); state.homeSig = null; viewHome(); };
    $$("[data-draft]").forEach((b) => (b.onclick = () => draftEvent(b)));
  }
  stopPoll();
  if (cases.some((c) => c.status === "running" || c.status === "queued")) refreshHome(nav);
}

function refreshHome(nav) {
  schedulePoll(() => viewHome().catch(() => { if (nav === state.nav) refreshHome(nav); }), 5000);
}

// A case idea becomes a case in one step; used on Home and on Case ideas.
async function draftEvent(b) {
  busy(b, true, "Starting…");
  try { const r = await api(`/api/events/${b.dataset.draft}/draft`, { method: "POST", json: { context: {} } }); location.hash = "#/case/" + r.id; }
  catch (e) { toast(e.message, true); busy(b, false); }
}

// What a case is doing, in words and with an icon, never colour alone.
const STATUS_LABEL = { ready: "Ready", running: "Writing", queued: "Waiting to start", failed: "Didn't finish" };
const STATUS_ICON = { ready: "check-circle", running: "refresh", queued: "clock", failed: "alert-triangle" };
const statusPill = (c) => `<span class="pill ${esc(c.status)}">${icon(STATUS_ICON[c.status] || "info")}${esc(STATUS_LABEL[c.status] || c.status)}${c.status === "running" ? ` <span class="tnum">${Number(c.progress) || 0}%</span>` : ""}</span>`;

function continueCard(c) {
  const busyNow = c.status === "running" || c.status === "queued", pct = Number(c.progress) || 0;
  return `<article class="card cont"><div class="cont-top"><a class="cont-title" href="#/case/${esc(c.id)}">${esc(c.title)}</a>${statusPill(c)}</div>
    ${busyNow ? `<div class="progress" role="progressbar" aria-valuemin="0" aria-valuemax="100" aria-valuenow="${pct}" aria-label="Writing progress"><div style="width:${pct}%"></div></div>
      <p class="small muted">${esc(c.stage || "Starting")}${c.notice ? " · " + esc(localTimes(c.notice)) : ""}</p><p class="small muted">You can leave this page. We'll tell you when it's ready.</p>
      <a class="btn ghost small" href="#/case/${esc(c.id)}">See progress</a>`
      : `<p class="small">${esc(c.error ? String(c.error).slice(0, 140) : "Something went wrong while writing this case.")}</p><a class="btn small" href="#/case/${esc(c.id)}">Open and try again</a>`}</article>`;
}

function caseRow(c, { menu = false } = {}) {
  const ctx = c.context || {};
  const meta = [ctx.industry, ctx.function, ctx.geography].filter(Boolean).join(" · ");
  return `<div class="case-item"><div><a href="#/case/${esc(c.id)}">${esc(c.title)}</a>
    <div class="small muted">${esc(meta)}${meta ? " · " : ""}updated ${when(c.updated_at)}</div>
    ${c.notice && (c.status === "queued" || c.status === "running") ? `<div class="small muted">${esc(localTimes(c.notice))}</div>` : ""}</div>
    ${statusPill(c)}${menu ? rowMenu(c) : ""}</div>`;
}

// The "..." menu at the end of a row. One handler for every menu on the page, set up below.
function rowMenu(c) {
  return `<div class="row-menu"><button type="button" class="btn quiet small icon-only" data-menu aria-haspopup="true" aria-expanded="false" aria-label="More actions for ${esc(c.title)}">${icon("more-horizontal")}</button>
    <div class="row-menu-pop" hidden><a class="menu-item" href="#/case/${esc(c.id)}">${icon("file-text")}Open</a>
      ${c.status === "ready" ? `<a class="menu-item" href="#/case/${esc(c.id)}/arena">${icon("trophy")}Run in Arena</a>` : ""}
      <button type="button" class="menu-item danger" data-del-case="${esc(c.id)}">${icon("trash")}Delete…</button></div></div>`;
}
function closeRowMenus(except) {
  $$(".row-menu-pop").forEach((p) => { if (p !== except && !p.hidden) { p.hidden = true; p.previousElementSibling?.setAttribute("aria-expanded", "false"); } });
}
document.addEventListener("click", (e) => {
  const b = e.target.closest?.("[data-menu]");
  if (b) { const pop = b.nextElementSibling, open = pop.hidden; closeRowMenus(pop); pop.hidden = !open; b.setAttribute("aria-expanded", String(open)); return; }
  closeRowMenus();
});
document.addEventListener("keydown", (e) => {
  if (e.key !== "Escape") return;
  const open = $$(".row-menu-pop").find((p) => !p.hidden);
  if (open) { const btn = open.previousElementSibling; closeRowMenus(); btn?.focus?.(); }
});

async function viewCases() {
  const cases = await api("/api/cases");
  const f = (state.casesUI ||= { q: "", status: "all", sort: "new" });
  app.innerHTML = `${hero("My cases", { sub: cases.length ? `${cases.length} case${cases.length === 1 ? "" : "s"}` : "", after: `<div class="hero-actions"><a class="btn" href="#/new">${icon("plus")} New case</a></div>` })}
    ${cases.length ? `<div class="card"><div class="filters">
        <div class="field grow"><label for="q" class="sr-only">Search your cases</label><input type="search" id="q" placeholder="Search by title, industry or topic" value="${esc(f.q)}" autocomplete="off"></div>
        <div class="field"><label for="fs" class="sr-only">Show</label><select id="fs"><option value="all">All cases</option><option value="ready">Ready</option><option value="busy">Being written</option><option value="failed">Didn't finish</option></select></div>
        <div class="field"><label for="so" class="sr-only">Sort by</label><select id="so"><option value="new">Newest first</option><option value="old">Oldest first</option><option value="title">Title A to Z</option></select></div>
      </div><p class="small muted" id="count" role="status"></p><div id="list"></div></div>`
      : `<div class="card"><div class="empty">${icon("file-text")}<h3>No cases yet</h3><p>Your cases will appear here. Start with a news link, a file or your own idea.</p><a class="btn" href="#/new">Create your first case</a></div></div>`}`;
  if (!cases.length) return;
  $("#fs").value = f.status; $("#so").value = f.sort;
  const draw = () => {
    f.q = $("#q").value; f.status = $("#fs").value; f.sort = $("#so").value;
    const q = f.q.trim().toLowerCase();
    const ok = (c) => (f.status === "all" || (f.status === "busy" ? c.status === "running" || c.status === "queued" : c.status === f.status)) && (c.title + " " + JSON.stringify(c.context || {})).toLowerCase().includes(q);
    const shown = cases.filter(ok).sort((a, b) => (f.sort === "title" ? String(a.title).localeCompare(String(b.title)) : f.sort === "old" ? a.updated_at - b.updated_at : b.updated_at - a.updated_at));
    $("#count").textContent = shown.length === cases.length ? `Showing all ${cases.length}.` : `Showing ${shown.length} of ${cases.length}.`;
    $("#list").innerHTML = shown.map((c) => caseRow(c, { menu: true })).join("")
      || `<div class="empty">${icon("search")}<h3>No cases match</h3><p>Try a different word, or show all cases.</p><button type="button" class="btn ghost" id="clear">Clear search and filters</button></div>`;
    if ($("#clear")) $("#clear").onclick = () => { $("#q").value = ""; $("#fs").value = "all"; draw(); $("#q").focus(); };
    $$("[data-del-case]").forEach((b) => (b.onclick = async () => {
      const c = cases.find((x) => x.id === b.dataset.delCase);
      closeRowMenus();
      if (!(await ask(`"${c.title}" and its study materials will be deleted for good.`, { title: "Delete this case?", confirmLabel: "Delete case" }))) return;
      await api("/api/cases/" + c.id, { method: "DELETE" });
      cases.splice(cases.indexOf(c), 1); toast("Case deleted."); viewCases();
    }));
  };
  $("#q").oninput = draw; $("#fs").onchange = draw; $("#so").onchange = draw; draw();
}

/* ------------------------------------------------------------------ Method 1 wizard */
// The stepper: where you are and how many steps remain.
function steps(n) {
  const names = ["Choose your source", "Check the context", "Write the case"];
  return `<ol class="steps" aria-label="Progress">${names.map((s, i) => `<li class="step ${i + 1 === n ? "on" : i + 1 < n ? "done" : ""}"${i + 1 === n ? ' aria-current="step"' : ""}><b>${i + 1 < n ? icon("check") : i + 1}</b><span>${s}${i + 1 < n ? `<span class="sr-only"> (done)</span>` : ""}</span></li>`).join("")}</ol>`;
}

// What was typed is kept in this browser (per person) so a closed tab or a slow connection does not lose it.
// A chosen file cannot be kept, so it is left out.
function saveDraft() {
  const w = state.wizard;
  if (!w || !w.owner) return;
  const { file, restored, ...rest } = w; // eslint-disable-line no-unused-vars
  if (!rest.url && !rest.text && !rest.topic && !rest.source) return store.del("draft:" + w.owner);
  if (!store.set("draft:" + w.owner, { ...rest, savedAt: Date.now() }) && rest.source) store.set("draft:" + w.owner, { ...rest, source: null, step: 1, savedAt: Date.now() });
}
let draftTimer = null;
function queueDraft() { clearTimeout(draftTimer); draftTimer = setTimeout(saveDraft, 600); }

async function viewNew() {
  const nav = state.nav;
  await loadStatus();
  if (nav !== state.nav) return;
  // What was typed survives a look at another page or a closed tab; "Start over" drops it.
  if (state.wizard?.owner !== state.me.id) {
    const d = store.get("draft:" + state.me.id);
    state.wizard = d && d.owner === state.me.id && (d.url || d.text || d.topic || d.source) ? { ...d, restored: true } : { owner: state.me.id, kind: "url" };
  }
  if (state.wizard.step === 2 && state.wizard.source) drawContextStep(); else drawSourceStep();
}

const startOver = () => { clearTimeout(draftTimer); store.del("draft:" + state.me.id); state.wizard = null; viewNew(); };

const restoredNotice = () => (state.wizard?.restored
  ? `<div class="callout info" role="status">${icon("info")}<div><b>We kept your unfinished case.</b> You were working on it ${state.wizard.savedAt ? "on " + when(state.wizard.savedAt / 1000) : "earlier"}. Carry on, or <button type="button" class="link" id="overDraft">start over</button>.</div></div>` : "");

// An optional extra under the usual choices: a topic in, three case ideas from the latest news out.
function ideasBox() {
  const w = state.wizard;
  return `<div class="card" id="ideaBox">
    <h2>Not sure what to write about?</h2>
    <p class="muted">Type a topic. We read the latest business news about it and suggest three cases you could write. Choose one to carry on, or ignore this and use a source above.</p>
    <div class="row"><div class="field"><label for="topic">Topic</label>
      <input id="topic" type="text" maxlength="160" placeholder="e.g. quick commerce, electric two-wheelers, airline pricing" value="${esc(w.topic || "")}" aria-describedby="topic-err">${errSlot("topic")}</div>
      <div class="field"><label for="region">Where in the world? <span class="hint">(optional)</span></label>
      <select id="region">${["", "India", "United States", "United Kingdom", "Singapore", "Australia", "Canada"].map((r) => `<option value="${r}" ${w.region === r ? "selected" : ""}>${r || "Anywhere"}</option>`).join("")}</select></div></div>
    <div id="ideas">${w.ideas ? ideasHtml(w.ideas) : ""}</div>
    <div class="actions"><button class="btn" id="suggest" type="button">${w.ideas ? "Suggest again" : "Suggest case ideas"}</button><span class="muted small" id="suggestHint"></span></div>
  </div>`;
}

function bindIdeasBox() {
  const w = state.wizard;
  $("#topic").oninput = () => { w.topic = $("#topic").value; setErr("topic", ""); queueDraft(); };
  $("#region").onchange = () => { w.region = $("#region").value; queueDraft(); };
  $("#topic").onkeydown = (e) => { if (e.key === "Enter") { e.preventDefault(); findIdeas(); } };
  $("#suggest").onclick = findIdeas;
  $$("#ideas [data-pick]").forEach((b) => (b.onclick = () => pickIdea(w.ideas[Number(b.dataset.pick)], b)));
}

const ideasHtml = (list) => list.length ? `<h3 class="picks-title">Three cases you could write</h3><div class="picks">${list.map((x, i) => `<article class="pick">
    <span class="pick-no" aria-hidden="true">${i + 1}</span>
    <div><h4>${esc(x.title)}</h4>
    ${x.protagonist ? `<p class="small muted">Decision maker: ${esc(x.protagonist)}</p>` : ""}
    <p><b>The dilemma:</b> ${esc(x.dilemma)}</p>
    ${x.why ? `<p><b>Why it teaches well:</b> ${esc(x.why)}</p>` : ""}
    ${x.concepts?.length ? `<p class="chips">${x.concepts.map((c) => `<span class="chip">${esc(c)}</span>`).join("")}</p>` : ""}
    <details class="small"><summary>Based on today's news</summary><ul>${x.based_on.map((n) => `<li><a href="${esc(n.url)}" target="_blank" rel="noopener noreferrer">${esc(n.title)}</a>${n.source ? ` <span class="muted">(${esc(n.source)})</span>` : ""}</li>`).join("")}</ul></details>
    <div class="actions"><button class="btn small" data-pick="${i}">Write this case</button></div></div></article>`).join("")}</div>`
  : `<p class="muted">We couldn't find recent news about that. Try a broader topic, or another region.</p>`;

async function findIdeas() {
  const w = state.wizard, b = $("#suggest");
  w.topic = $("#topic").value.trim(); w.region = $("#region").value;
  if (w.topic.length < 3) { setErr("topic", "Enter a topic of at least three letters, such as \"quick commerce\"."); return $("#topic").focus(); }
  busy(b, true, "Reading the latest news…"); $("#suggestHint").textContent = "This usually takes 10 to 40 seconds.";
  const nav = state.nav;
  try {
    const r = await api("/api/topics/suggest", { method: "POST", json: { topic: w.topic, region: w.region } });
    w.ideas = r.ideas;
    if (nav !== state.nav) return;
    drawSourceStep();
    $("#ideaBox").scrollIntoView?.({ block: "nearest" });
  } catch (e) { toast(e.message, true); busy(b, false); $("#suggestHint").textContent = ""; }
}

async function pickIdea(idea, b) {
  const w = state.wizard, nav = state.nav, lead = idea.based_on[0];
  $$("#ideas button").forEach((x) => (x.disabled = true));
  busy(b, true, "Reading the news…"); $("#suggestHint").textContent = "We read the story behind this idea. This usually takes 20 to 60 seconds.";
  try {
    w.source = await api("/api/sources/news", { method: "POST", json: { title: idea.title, dilemma: idea.dilemma, industry: idea.industry,
      lead_title: lead.title, lead_url: lead.url, lead_summary: idea.summary || "" } });
    w.step = 2; w.fields = {};
    if (nav !== state.nav) return toast("Your case idea is ready. Open New case to carry on.");
    drawContextStep();
  } catch (e) { toast(e.message, true); $$("#ideas button").forEach((x) => (x.disabled = false)); busy(b, false); $("#suggestHint").textContent = ""; }
}

const SOURCES = [["url", "link", "Web link", "A news or magazine article"], ["file", "upload", "Upload a file", "PDF, Word, text or audio"], ["voice", "mic", "Speak", "Describe the situation aloud"], ["text", "edit", "Type or paste", "Notes, or the article text"]];

function drawSourceStep() {
  const w = state.wizard;
  w.step = 1;
  app.innerHTML = `${hero("Create a new case")}${steps(1)}
    ${restoredNotice()}
    <div class="card">
      <h2>Step 1 of 3: What should the case be based on?</h2>
      <fieldset class="src-pick"><legend>Choose one source</legend>
        <div class="src-cards">${SOURCES.map(([k, ic, t, d]) => `<label class="src-card"><input type="radio" name="kind" value="${k}" ${w.kind === k ? "checked" : ""}><span class="src-body">${icon(ic, "lg")}<b>${t}</b><span class="small muted">${d}</span></span></label>`).join("")}</div>
      </fieldset>
      ${errSummary()}
      <div id="srcInput"></div>
      ${aiNotice()}
      <div class="actions"><button class="btn" id="next">Continue ${icon("arrow-right")}</button>${w.url || w.text || w.file ? `<button class="btn ghost" id="over" type="button">Start over</button>` : ""}<span class="muted small" id="nextHint" role="status"></span></div>
    </div>${ideasBox()}`;
  bindIdeasBox();
  $$("input[name=kind]").forEach((r) => (r.onchange = () => { w.kind = r.value; drawSourceInput(); queueDraft(); }));
  if ($("#over")) $("#over").onclick = startOver;
  if ($("#overDraft")) $("#overDraft").onclick = startOver;
  drawSourceInput();
  $("#next").onclick = readSource;
}

// Only the part below the choices changes when another source is chosen, so the choice keeps keyboard focus.
function drawSourceInput() {
  const w = state.wizard, box = $("#srcInput");
  if (w.kind === "url") {
    box.innerHTML = `<div class="field"><label for="url">Paste the article's web address</label><input id="url" type="url" inputmode="url" autocomplete="off" placeholder="https://www.example.com/news/company-faces-…" value="${esc(w.url || "")}" aria-describedby="url-hint url-err"><div class="hint" id="url-hint">The page must be public. If the site has a paywall, save it as a PDF and choose <b>Upload a file</b>.</div>${errSlot("url")}</div>`;
  } else if (w.kind === "file") {
    box.innerHTML = `<div class="field"><input id="file" type="file" class="sr-only" accept=".pdf,.docx,.txt,.md,.mp3,.m4a,.wav,.ogg,.webm,.mp4,.aac" aria-describedby="file-hint file-err"><label class="drop" id="drop" for="file">${icon("upload", "lg")}<br><b>Choose a file</b> or drag it here<div class="small muted" id="file-hint">PDF, Word (.docx), text (.txt) or audio (.mp3, .m4a, .wav), up to 25 MB</div><div id="fname" class="fname" aria-live="polite"></div></label>${errSlot("file")}${w.restored && !w.file ? `<p class="small muted">Files are not kept in drafts. Choose your file again.</p>` : ""}</div>`;
    const drop = $("#drop"), fi = $("#file");
    const pick = (f) => { w.file = f; $("#fname").textContent = f ? "Selected: " + f.name : ""; setErr("file", ""); };
    fi.onchange = () => pick(fi.files[0]);
    drop.ondragover = (e) => { e.preventDefault(); drop.classList.add("over"); };
    drop.ondragleave = () => drop.classList.remove("over");
    drop.ondrop = (e) => { e.preventDefault(); drop.classList.remove("over"); pick(e.dataTransfer.files[0]); };
    if (w.file) pick(w.file);
  } else if (w.kind === "voice") {
    const SR = window.SpeechRecognition || window.webkitSpeechRecognition;
    box.innerHTML = `<div class="mic-row">
        ${SR ? `<button class="btn" type="button" id="mic" aria-pressed="false">${icon("mic")} Start speaking</button><p id="micHint" class="muted" role="status">Describe the business situation, then press the button again to stop.</p>` : `<p class="muted">Live dictation works in Chrome and Edge. In this browser, record a voice memo on your phone and choose <b>Upload a file</b>, or type below.</p>`}
      </div>
      <div class="field"><label for="txt">What you said <span class="hint">(you can correct it here)</span></label><textarea id="txt" rows="8" placeholder="For example: A major Indian retail company is struggling with declining customer loyalty despite expanding its digital presence…" aria-describedby="txt-hint txt-err">${esc(w.text || "")}</textarea>${errSlot("txt")}<div class="hint" id="txt-hint">Mention the company or industry, what happened, the numbers you know, and the decision the manager faces. ${SR ? "Live dictation uses your browser's speech service, which may send the audio to the browser maker." : ""}</div></div>`;
    if (SR) setupDictation(SR);
  } else {
    box.innerHTML = `<div class="field"><label for="txt">Paste the article text or type your notes</label><textarea id="txt" rows="12" placeholder="Paste text here…" aria-describedby="txt-hint txt-err">${esc(w.text || "")}</textarea><div class="hint" id="txt-hint">At least a few sentences, 200 characters or more.</div>${errSlot("txt")}</div>`;
  }
  for (const [id, key] of [["#url", "url"], ["#txt", "text"]]) { const el = $(id); if (el) el.oninput = () => { w[key] = el.value; setErr(id.slice(1), ""); queueDraft(); }; }
}

function setupDictation(SR) {
  const rec = new SR(); rec.continuous = true; rec.interimResults = true; rec.lang = navigator.language || "en-IN";
  let on = false, base = "";
  const mic = $("#mic"), txt = $("#txt");
  const label = (listening) => { mic.classList.toggle("rec", listening); mic.innerHTML = listening ? `${icon("stop")} Stop` : `${icon("mic")} Start speaking`; mic.setAttribute("aria-pressed", String(listening)); };
  rec.onresult = (e) => {
    let fin = "", interim = "";
    for (let i = e.resultIndex; i < e.results.length; i++) { const t = e.results[i][0].transcript; if (e.results[i].isFinal) fin += t + " "; else interim += t; }
    base += fin; txt.value = (base + interim).trim(); state.wizard.text = txt.value; queueDraft();
  };
  rec.onend = () => { if (on && mic.isConnected) rec.start(); }; // leaving the page stops the microphone
  rec.onerror = (e) => { if (e.error === "not-allowed") { toast("Allow microphone access in your browser, then press Start speaking again.", true); on = false; label(false); } };
  mic.onclick = () => {
    on = !on; label(on);
    $("#micHint").textContent = on ? "Listening… speak naturally. Press the button again when you're done." : "Stopped. Check the text below, then press Continue.";
    if (on) { base = txt.value ? txt.value + " " : ""; rec.start(); } else rec.stop();
  };
}

async function readSource() {
  const w = state.wizard, b = $("#next");
  const fd = new FormData(); fd.append("kind", w.kind);
  let rules;
  if (w.kind === "url") rules = [["url", (v) => (!v ? "Paste the web address of an article." : !/^https?:\/\/\S+\.\S+/i.test(v) ? "Enter a full web address that starts with http:// or https://." : "")]];
  else if (w.kind === "file") rules = [["file", () => (!w.file ? "Choose a file to read." : w.file.size > 25 * 1024 * 1024 ? "That file is over 25 MB. Choose a smaller one." : "")]];
  else rules = [["txt", (v) => (v.length < 200 ? `Add a little more detail: at least 200 characters (you have ${v.length}).` : "")]];
  if (!validateForm(rules)) return;
  if (w.kind === "url") { w.url = $("#url").value.trim(); fd.append("url", w.url); }
  else if (w.kind === "file") fd.append("file", w.file);
  else { w.text = $("#txt").value.trim(); fd.append("text", w.text); }
  busy(b, true, "Reading your source…"); $("#nextHint").textContent = "This usually takes 20 to 60 seconds. You can stay on this page.";
  const nav = state.nav;
  try {
    w.source = await api("/api/sources/read", { method: "POST", body: fd });
    w.step = 2; w.fields = {}; w.restored = false; saveDraft();
    if (nav !== state.nav) return toast("Your source has been read. Open New case to carry on.");
    drawContextStep();
  } catch (e) { toast(e.message, true); busy(b, false); $("#nextHint").textContent = ""; }
}

function selectField(key, label, hint, value) {
  return `<div class="field"><label for="c_${key}">${label} <span class="hint">${hint || ""}</span></label>
    <input type="text" id="c_${key}" list="l_${key}" value="${esc(value || "")}" placeholder="Choose or type…">
    <datalist id="l_${key}">${OPTS[key].map((o) => `<option value="${esc(o)}">`).join("")}</datalist></div>`;
}

function drawContextStep() {
  const w = state.wizard, s = w.source, a = s.analysis || {}, sc = a.suggested_context || {};
  app.innerHTML = `${hero("Create a new case")}${steps(2)}
    ${restoredNotice()}
    <div class="card" id="context">
      <h2>Step 2 of 3: Check the teaching context</h2>
      <div class="ai-suggest"><b>We read your source (${s.chars.toLocaleString()} characters).</b> ${esc(a.summary || "")}
        ${a.case_worthiness != null ? `<div class="small">${meter("Case potential", a.case_worthiness)} ${esc(a.case_worthiness_reason || "")}</div>` : ""}</div>
      <p class="muted">We filled these in from the source. Change anything that doesn't fit your course.</p>
      <div class="field"><label for="c_title">Working title <span class="hint">(the AI will suggest a better one)</span></label><input type="text" id="c_title" value="${esc(s.title || a.headline || "")}"></div>
      <div class="row">${selectField("industry", "Industry", "", sc.industry)}${selectField("function", "Business function", "", sc.function)}</div>
      <div class="row"><div class="field"><label for="c_audience">Students</label><select id="c_audience"><option>MBA / PGDM</option><option>Undergraduate</option><option>Executive education</option><option>PhD / Doctoral</option></select></div>
        <div class="field"><label for="c_length">Case length</label><select id="c_length"><option value="short">Short (about 1,500 words, 45-min class)</option><option value="standard" selected>Standard (about 3,000 words)</option><option value="long">Long (about 5,000 words)</option></select></div></div>
      <details class="more"><summary>More about the setting and style <span class="hint">(optional)</span></summary>
        <div class="row">${selectField("role", "Protagonist's role", "(who makes the decision)", sc.role)}${selectField("maturity", "Organisation maturity", "", sc.maturity)}</div>
        <div class="row">${selectField("geography", "Geography", "", sc.geography)}
          <div class="field"><label for="c_disguise">Company names</label><select id="c_disguise"><option value="no">Use real names from the source</option><option value="yes">Disguise the company (change names)</option></select></div></div>
        <div class="row">
          <div class="field"><label for="c_course">Course</label><input type="text" id="c_course" placeholder="e.g. Marketing Management, Term 2"></div>
          <div class="field"><label for="c_language">Language</label><input type="text" id="c_language" value="English" list="l_lang"><datalist id="l_lang"><option value="English"><option value="Hindi"><option value="Spanish"><option value="French"><option value="German"><option value="Arabic"></datalist></div></div>
        <div class="field"><label for="c_focus">Anything else the case should emphasise?</label>
          <textarea id="c_focus" rows="3" placeholder="e.g. Make students calculate customer lifetime value. Focus on ethical trade-offs."></textarea></div>
      </details>
      ${materialChoices()}
      <details><summary>See the text we read from your source</summary><div class="preview">${esc(s.text.slice(0, 6000))}${s.text.length > 6000 ? "\n…" : ""}</div></details>
      ${aiNotice()}
      <div class="actions"><button class="btn ghost" id="back" type="button">${icon("arrow-left")} Back</button><button class="btn" id="go" type="button">Write my case</button><button class="btn quiet" id="over" type="button">Start over</button></div>
    </div>`;
  w.step = 2;
  const typed = $$("#context [id^=c_], #context input[name=material]");
  const slot = (el) => (el.type === "checkbox" ? "m_" + el.value : el.id);
  w.fields ||= {};
  typed.forEach((el) => {
    const box = el.type === "checkbox", key = slot(el);
    if (key in w.fields) el[box ? "checked" : "value"] = w.fields[key];
    el.oninput = () => { w.fields[key] = box ? el.checked : el.value; queueDraft(); };
  });
  // A field that was changed inside the closed section must stay visible.
  const more = $(".more");
  if (more && Object.keys(w.fields).some((k) => /^c_(role|maturity|geography|disguise|course|language|focus)$/.test(k))) more.open = true;
  if ($("#overDraft")) $("#overDraft").onclick = startOver;
  $("#over").onclick = startOver;
  $("#back").onclick = () => { saveDraft(); drawSourceStep(); };
  $("#go").onclick = async () => {
    const g = (k) => $("#c_" + k).value.trim();
    const ctx = { industry: g("industry"), function: g("function"), role: g("role"), maturity: g("maturity"), geography: g("geography"),
      audience: g("audience"), length: g("length"), disguise: g("disguise") === "yes" ? "Yes, disguise company and people names" : "", course: g("course"), language: g("language"), focus: g("focus") };
    const b = $("#go"); busy(b, true, "Starting…");
    try {
      const r = await api("/api/cases", { method: "POST", json: { source_kind: s.kind, source_ref: s.ref || "", source_text: s.text, title: g("title"), context: ctx, analysis: s.analysis || null, materials: chosenMaterials() } });
      clearTimeout(draftTimer); store.del("draft:" + state.me.id);
      state.wizard = null;
      location.hash = "#/case/" + r.id;
    } catch (e) { toast(e.message, true); busy(b, false); }
  };
}

/* ------------------------------------------------------------------ case view */
const STAGES = ["Reading and analysing your source", "Designing the decision dilemma", "Writing the case narrative", "Building stakeholder views and exhibits", "Writing the teaching note", "Running quality checks"];

// A question with two honest answers. The shared dialog when it is there, the browser's own box otherwise.
async function confirmDialog({ title, message, confirmLabel, cancelLabel = "Cancel", danger = false }) {
  const u = ui();
  if (u?.confirm) return !!(await u.confirm({ title, body: message, confirmLabel, cancelLabel, danger }));
  return typeof confirm === "function" ? confirm(message) : false;
}
// Edits live only in the page until they are saved: ask before anything replaces them. Resolves true when it is safe to go on.
async function leaveEdits(message = "You have changes that are not saved. Leave without saving them?") {
  if (!unsaved()) { state.editing = false; return true; }
  const ok = await confirmDialog({ title: "Discard your edits?", message, confirmLabel: "Discard edits", cancelLabel: "Keep editing", danger: true });
  if (ok) state.editing = false;
  return ok;
}

const callout = (kind, html, role = "") => `<div class="callout ${kind}"${role ? ` role="${role}"` : ""}>${icon({ info: "info", warn: "alert-triangle", danger: "alert-circle", success: "check-circle" }[kind] || "info")}<div>${html}</div></div>`;
const crumbTrail = (items) => `<nav aria-label="Breadcrumb" class="no-print"><ol class="crumbs">${items.map(([label, href]) => `<li>${href ? `<a href="${esc(href)}">${esc(label)}</a>` : `<span aria-current="page">${esc(label)}</span>`}</li>`).join("")}</ol></nav>`;
const clock = (s) => { s = Math.max(0, Math.floor(s)); return s >= 60 ? `${Math.floor(s / 60)} min ${s % 60} s` : `${s} s`; };
const reduceMotion = () => typeof matchMedia === "function" && matchMedia("(prefers-reduced-motion: reduce)").matches;

// Claim chips: how a statement is backed. Always an icon and a word, never colour alone (also used by Case Arena feedback).
const CLAIMS = { evidence: ["check-circle", "Evidence", "stated in the source"], inference: ["arrow-right", "Inference", "reasoned from the evidence"], assumption: ["flag", "Assumption", "added to make the case teachable"], unsupported: ["alert-triangle", "Unsupported", "no backing found"] };
const claimChip = (type, label) => { const [ic, name] = CLAIMS[type] || CLAIMS.unsupported; return `<span class="claim claim-${CLAIMS[type] ? type : "unsupported"}">${icon(ic, "sm")}<span>${esc(label || name)}</span></span>`; };
const claimLegend = () => `<p class="claim-legend small muted">${Object.keys(CLAIMS).map((k) => `${claimChip(k)} ${CLAIMS[k][2]}`).join(" &middot; ")}</p>`;

async function viewCase(id, tab) {
  const nav = state.nav;
  app.innerHTML = `<div class="case-page" aria-busy="true"><span class="sr-only" role="status">Loading the case</span><div class="skeleton title"></div><div class="skeleton short"></div><div class="skeleton block"></div></div>`;
  await loadStatus();
  const c = await api("/api/cases/" + id);
  if (nav !== state.nav) return;
  stopPoll();
  if (c.status === "queued" || c.status === "running") return drawProgress(c);
  if (c.status === "failed") return drawFailed(c);
  drawCase(c, TABS.some(([k]) => k === tab) ? tab : "case");
}

function drawProgress(c) {
  const idx = STAGES.indexOf(c.stage), pct = Math.max(0, Math.min(100, Number(c.progress) || 0));
  const stage = c.stage || (c.status === "queued" ? "Waiting for a free slot" : "Starting");
  app.innerHTML = `<div class="case-page gen">
    ${crumbTrail([["My cases", "#/cases"], [c.title]])}
    <header class="case-top"><h1>Writing your case</h1><p class="case-sub">${esc(c.title)}</p></header>
    <section class="card gen-card" aria-labelledby="genStage">
      <h2 id="genStage" class="gen-stage"><span class="spinner dark" aria-hidden="true"></span> ${esc(stage)}</h2>
      <div class="progress" role="progressbar" aria-label="Case progress" aria-valuemin="0" aria-valuemax="100" aria-valuenow="${pct}"><div style="width:${pct}%"></div></div>
      <p class="gen-meta"><b>${pct}%</b> done<span id="genElapsed"></span> &middot; usually 3 to 8 minutes, longer if an AI service is busy</p>
      ${c.notice ? callout("warn", esc(localTimes(c.notice)), "status") : ""}
      <ol class="stage-list">${STAGES.map((s, i) => { const done = idx > i || pct === 100, now = !done && idx === i; return `<li class="${done ? "done" : now ? "now" : ""}"><span>${s}</span><span class="st-state">${done ? "Done" : now ? "In progress" : "Waiting"}</span></li>`; }).join("")}</ol>
      ${(c.materials || []).length ? `<p class="muted small">After the case: ${c.materials.map(materialLabel).join(", ")}.</p>` : ""}
    </section>
    ${callout("info", `<b>You can leave this page.</b> The case will appear in My cases, and you will get an Inbox message${state.status.email ? " and an email" : ""} when it is ready.`)}
  </div>`;
  if (state.genStage !== c.stage) { state.genStage = c.stage; announce(`${stage}, ${pct} percent`); }
  tickElapsed(c, state.nav);
  pollProgress(c, state.nav);
}

// Elapsed time counts up each second without asking the server. Stops when the page is left or redrawn.
function tickElapsed(c, nav) {
  clearTimeout(state.tick);
  const since = Number(c.created_at);
  if (!since) return;
  const paint = () => { const el = $("#genElapsed"); if (el) el.textContent = ` · ${clock(Date.now() / 1000 - since)} elapsed`; return !!el; };
  paint();
  const loop = () => { state.tick = setTimeout(() => { if (nav === state.nav && paint()) loop(); }, 1000); };
  loop();
}

function pollProgress(c, nav) {
  schedulePoll(async () => {
    const n = await api("/api/cases/" + c.id).catch(() => null);
    if (nav !== state.nav) return;
    if (!n) return pollProgress(c, nav);
    if (n.status === "ready" || n.status === "failed") {
      clearTimeout(state.tick);
      if (n.status === "ready") { drawCase(n); toast("Your case is ready!"); } else drawFailed(n);
    } else if (n.stage !== c.stage || n.progress !== c.progress || n.notice !== c.notice) drawProgress(n);
    else pollProgress(c, nav);
  }, 3000);
}

// What went wrong, in words a teacher can act on. The original message stays available underneath.
function plainReason(err) {
  const e = String(err || "");
  if (/429|rate|quota|limit|busy|overload|capacity|unavailable|50[234]/i.test(e)) return "The AI service was too busy, or it reached its limit. This usually clears within a few minutes.";
  if (/timed? ?out|too long/i.test(e)) return "An AI service took too long to answer.";
  if (/paywall|blocked|forbidden|403|read|fetch|extract|too short|empty/i.test(e)) return "Casewright could not read enough from the source you gave it.";
  if (/key|auth|credential|provider|not set up|configured/i.test(e)) return "No AI service is available right now.";
  return "Something went wrong while the case was being written.";
}

function drawFailed(c) {
  app.innerHTML = `<div class="case-page gen">
    ${crumbTrail([["My cases", "#/cases"], [c.title]])}
    <header class="case-top"><h1>We couldn't finish this case</h1><p class="case-sub">${esc(c.title)}</p></header>
    <section class="card">
      ${callout("danger", `<b>${esc(plainReason(c.error))}</b> Your source is saved, so you have not lost any work.`)}
      ${c.notice ? callout("warn", esc(localTimes(c.notice)), "status") : ""}
      <h2>What you can do</h2>
      <ol class="steps-list"><li><b>Try again.</b> This often works the second time.</li>
        <li><b>Use a different source.</b> If a web link keeps failing, save the page as a PDF and upload that instead.</li>
        <li><b>Ask your administrator</b> if it keeps failing. Give them the details below.</li></ol>
      <details><summary>Details for your administrator</summary><p class="small">${esc(c.error || "No further details were recorded.")}</p></details>
      ${aiNotice()}
      <div class="actions"><button class="btn" id="retry">${icon("refresh")} Try again</button><a class="btn ghost" href="#/new">Use a different source</a><button class="btn quiet danger" id="del">${icon("trash")} Delete this case</button></div>
    </section></div>`;
  $("#retry").onclick = async () => {
    const b = $("#retry"); busy(b, true, "Starting…");
    try { await api(`/api/cases/${c.id}/retry`, { method: "POST" }); await viewCase(c.id); }
    catch (e) { toast(e.message, true); busy(b, false); }
  };
  $("#del").onclick = () => deleteCase(c);
}

const TABS = [["case", "Case"], ["exhibits", "Exhibits"], ["stakeholders", "Stakeholders"], ["tn", "Teaching note"], ["materials", "Study materials"], ["quality", "Quality check"], ["source", "Source"]];

// On a phone the row of tabs scrolls sideways: keep the current one in sight.
function showTab(el) { if (el?.parentElement) el.parentElement.scrollLeft = el.offsetLeft - el.parentElement.offsetLeft - 24; }

// A small menu button (Teach this case). Arrow keys move, Escape closes and gives focus back to the button.
function closeMenus(back = false) {
  $$(".menu-pop:not([hidden])").forEach((pop) => {
    pop.hidden = true;
    const btn = pop.previousElementSibling;
    btn.setAttribute("aria-expanded", "false");
    if (back) btn.focus();
  });
}
function wireMenu(btn, pop) {
  const items = () => $$('[role="menuitem"]', pop);
  const open = () => { closeMenus(); pop.hidden = false; btn.setAttribute("aria-expanded", "true"); items()[0]?.focus(); };
  btn.onclick = () => (pop.hidden ? open() : closeMenus(true));
  btn.onkeydown = (e) => { if (e.key === "ArrowDown" && pop.hidden) { e.preventDefault(); open(); } };
  pop.onkeydown = (e) => {
    const list = items(), at = list.indexOf(document.activeElement);
    const go = { ArrowDown: (at + 1) % list.length, ArrowUp: (at - 1 + list.length) % list.length, Home: 0, End: list.length - 1 }[e.key];
    if (go !== undefined) { e.preventDefault(); list[go].focus(); }
    else if (e.key === "Escape") { e.preventDefault(); e.stopPropagation(); closeMenus(true); }
    else if (e.key === "Tab") closeMenus();
  };
}
document.addEventListener("click", (e) => { if (!e.target.closest?.(".menu-wrap")) closeMenus(); });

function drawCase(c, tab = "case") {
  const p = c.package;
  state.case = c; state.pkg = p; state.editing = false; state.tab = tab;
  stopPoll(); // the materials tab starts its own
  clearTimeout(state.tick);
  const chips = Object.entries(c.context || {}).filter(([k, v]) => v && ["industry", "function", "role", "maturity", "geography", "audience"].includes(k)).map(([, v]) => `<span class="chip">${esc(v)}</span>`);
  app.innerHTML = `<div class="case-page" data-tab="${tab}">
    <header class="case-top no-print">
      ${crumbTrail([["My cases", "#/cases"], [c.title]])}
      <h1>${esc(c.title)}</h1>
      <div class="case-meta">
        <span class="status" data-status="ready">${icon("check-circle", "sm")}<span>Ready</span></span>
        ${p.demo ? `<span class="chip sample">Sample (demo mode)</span>` : ""}${chips.join("")}
        ${c.updated_at ? `<span class="muted small">Updated ${esc(when(c.updated_at))}</span>` : ""}
      </div>
      <div class="case-actions">
        <div class="menu-wrap">
          <button class="btn" id="teach" aria-haspopup="menu" aria-expanded="false" aria-controls="teachMenu">${icon("trophy")} Teach this case ${icon("chevron-down", "sm")}</button>
          <div class="menu-pop" id="teachMenu" role="menu" aria-label="Teach this case" hidden>
            <a class="menu-item" role="menuitem" href="#/case/${c.id}/materials">${icon("layers")}<span><b>Study materials</b><small>Cards, role-play, classroom activities, infographic</small></span></a>
            <a class="menu-item" role="menuitem" href="#/case/${c.id}/arena">${icon("trophy")}<span><b>Run in Arena</b><small>A live game for your class</small></span></a>
            <a class="menu-item" role="menuitem" href="#/case/${c.id}/quiz">${icon("bar-chart")}<span><b>Run a live quiz</b><small>Quick questions on phones</small></span></a>
            <button class="menu-item" role="menuitem" id="share" type="button">${icon("share")}<span><b>Share with students</b><small>A link, no account needed</small></span></button>
            <button class="menu-item" role="menuitem" id="dl" type="button">${icon("download")}<span><b>Export</b><small>Word files, or save as PDF</small></span></button>
          </div>
        </div>
        <button class="btn ghost" id="edit" type="button">${icon("edit")} Edit</button>
        <button class="btn ghost" id="print" type="button">${icon("printer")} Print</button>
        <button class="btn quiet" id="more" type="button">${icon("clock")} History</button>
      </div>
    </header>
    ${(p.notices || []).length ? `<div class="case-notice no-print"><b>Please note:</b><ul>${p.notices.map((n) => `<li>${esc(n)}</li>`).join("")}</ul></div>` : ""}
    <p class="small muted no-print draft-note">This is an AI-written draft. Check facts, figures and quotes before you teach or share it.</p>
    <div class="tabs no-print" role="group" aria-label="Parts of the case">${TABS.map(([k, l]) => `<button type="button" data-t="${k}" class="${k === tab ? "on" : ""}"${k === tab ? ` aria-current="true"` : ""}>${l}</button>`).join("")}</div>
    <div class="case-layout">
      <aside class="outline no-print" id="outlineBox" aria-label="On this page" hidden><p class="outline-title">On this page</p><ol id="outline"></ol></aside>
      <div class="case-main">
        <div id="editbar" class="editbar no-print" role="region" aria-label="Editing" hidden>
          <p class="editbar-msg">${icon("edit")}<span><b>Editing.</b> <span id="editState" aria-live="polite">Click any highlighted text to change it. Nothing is saved until you press Save changes.</span></span></p>
          <div class="editbar-actions"><button class="btn small" id="save" type="button">${icon("check")} Save changes</button><button class="btn ghost small" id="cancel" type="button">Discard</button></div>
        </div>
        <div id="pane"></div>
      </div>
    </div>
  </div>`;
  $$(".tabs button").forEach((b) => (b.onclick = async () => {
    if (!(await leaveEdits())) return;
    history.replaceState(null, "", `#/case/${c.id}/${b.dataset.t}`); // a refresh stays on this tab
    state.hash = location.hash;
    drawCase(state.case, b.dataset.t);
  }));
  showTab($(".tabs button.on"));
  wireMenu($("#teach"), $("#teachMenu"));
  $("#edit").onclick = () => setEditing(true);
  $("#cancel").onclick = async () => { if (await leaveEdits("Your changes are not saved and will be lost.")) { drawCase(state.case, tab); announce("Edits discarded."); } };
  $("#save").onclick = saveEdits;
  $("#share").onclick = () => { closeMenus(true); shareDialog(); };
  $("#dl").onclick = () => { closeMenus(true); downloadDialog(); };
  $("#print").onclick = () => window.print();
  $("#more").onclick = moreDialog;
  $("#pane").addEventListener("input", () => { if (state.editing) $("#editState").textContent = "You have unsaved changes."; });
  drawPane(tab);
  $("#edit").hidden = !$("#pane [data-path]"); // only the tabs made of case text can be edited
}

function setEditing(on) {
  if (on && !state.editing) state.before = editedText();
  state.editing = on;
  $("#editbar").hidden = !on; $("#pane").classList.toggle("editing", on);
  $("#edit").disabled = on;
  $$("#pane [data-path]").forEach((el) => (el.contentEditable = on ? "plaintext-only" : "false"));
  if (on) { announce("Editing is on. Press Save changes when you are done."); $("#pane [data-path]")?.focus?.(); }
}

function ed(path, text, tag = "div", cls = "") {
  return `<${tag} class="ed ${cls}" data-path="${path}">${esc(text)}</${tag}>`;
}
function edLines(path, arr, ordered = false) {
  const t = ordered ? "ol" : "ul";
  return `<${t}>${(arr || []).map((x, i) => `<li>${ed(`${path}.${i}`, x, "span")}</li>`).join("")}</${t}>`;
}
function aiBox(part, placeholder) {
  return `<div class="ai-box no-print"><label class="sr-only" for="aiInstr">Tell the AI what to change</label><input type="text" id="aiInstr" placeholder="${esc(placeholder)}" autocomplete="off"><button class="btn small" id="aiGo" data-part="${part}" type="button">${icon("sparkles")} Revise with AI</button></div>${aiNotice()}`;
}

// Numbers line up on the right. The first column is the row label, so it stays on the left.
const NUMERIC = /^[\s(+\-−–]*[$€£₹¥]?\s*\d[\d,.\s]*\s*(?:%|x|bn|m|k|pp|bps)?\)?\s*$/i;
const numericCol = (e, j) => j > 0 && (e.rows || []).length > 0 && e.rows.every((r) => r[j] == null || r[j] === "" || NUMERIC.test(String(r[j])));

// A case drafted from a news item that could not be read stores {"title","url"} as its reference.
function sourceLine(kind, ref) {
  let url = ref, label = ref;
  if (kind === "event") {
    try { const e = JSON.parse(ref); url = e.url; label = e.title || e.url; } catch {}
  }
  const link = safeUrl(url) ? `<a href="${esc(url)}" target="_blank" rel="noopener noreferrer">${esc(label)}</a>` : esc(label);
  return `Type: ${esc(kind === "event" ? "news event" : kind)}${link ? " &middot; " + link : ""}`;
}

function drawPane(tab) {
  const p = state.pkg, bp = p.blueprint || {}, n = p.narrative || {}, ex = p.exhibits || {}, tn = p.teaching_note || {};
  const pane = $("#pane");
  if (tab === "case") {
    pane.innerHTML = aiBox("narrative", "e.g. Make the opening more dramatic, or add more detail about competitors") + `<div class="doc">
      ${ed("blueprint.title", bp.title, "h2", "doc-title")}${bp.subtitle ? ed("blueprint.subtitle", bp.subtitle, "p", "subtitle") : ""}
      <div class="disclaimer">Prepared by ${esc(state.me.name)}${state.me.institution ? ", " + esc(state.me.institution) : ""}. This case was developed solely as the basis for class discussion. It is not intended to serve as an endorsement, source of primary data, or illustration of effective or ineffective management.</div>
      ${ed("narrative.opening", n.opening)}
      ${(n.sections || []).map((s, i) => `${ed(`narrative.sections.${i}.heading`, s.heading, "h2")}${ed(`narrative.sections.${i}.body`, s.body)}`).join("")}
      <h2>The Decision</h2>${ed("narrative.closing", n.closing)}
      <details class="no-print"><summary>Case design (blueprint): dilemma, options and objectives</summary>
        <p><b>Protagonist:</b> ${esc(bp.protagonist?.name)}, ${esc(bp.protagonist?.title)}. <span class="muted">${esc(bp.protagonist?.background)}</span></p>
        <p><b>Decision question:</b> ${ed("blueprint.decision_question", bp.decision_question, "span")}</p>
        <p><b>Central dilemma:</b> ${ed("blueprint.central_dilemma", bp.central_dilemma, "span")}</p>
        <p><b>Options:</b></p><ul>${(bp.options || []).map((o) => `<li><b>${esc(o.name)}</b>: ${esc(o.description)}</li>`).join("")}</ul>
        <p><b>Learning objectives:</b></p>${edLines("blueprint.learning_objectives", bp.learning_objectives)}
        <p><b>Frameworks:</b> ${esc((bp.frameworks || []).join(", "))}</p><p><b>Fits courses:</b> ${esc((bp.courses || []).join(", "))}</p>
      </details></div>`;
  } else if (tab === "exhibits") {
    pane.innerHTML = aiBox("exhibits", "e.g. Add a 5-year income statement, or convert figures to US dollars") + `<div class="doc wide">${(ex.exhibits || []).map((e, i) => `
      <h2>Exhibit ${i + 1}: ${ed(`exhibits.exhibits.${i}.title`, e.title, "span")}</h2>
      <div class="table-wrap tall" tabindex="0" role="region" aria-label="Exhibit ${i + 1}, scrolls sideways if it is wide"><table class="ex"><caption class="sr-only">Exhibit ${i + 1}: ${esc(e.title)}</caption><thead><tr>${(e.columns || []).map((h, j) => `<th scope="col"${numericCol(e, j) ? ` class="num"` : ""}>${ed(`exhibits.exhibits.${i}.columns.${j}`, h, "span")}</th>`).join("")}</tr></thead>
      <tbody>${(e.rows || []).map((r, ri) => `<tr>${(e.columns || []).map((_, j) => `<td${numericCol(e, j) ? ` class="num"` : ""}>${ed(`exhibits.exhibits.${i}.rows.${ri}.${j}`, r[j] ?? "", "span")}</td>`).join("")}</tr>`).join("")}</tbody></table></div>
      ${e.note ? `<div class="ex-note">Note: ${ed(`exhibits.exhibits.${i}.note`, e.note, "span")}</div>` : ""}
      <div class="ex-note">Source: ${ed(`exhibits.exhibits.${i}.source`, e.source, "span")}</div>`).join("") || "<p>No exhibits.</p>"}</div>`;
  } else if (tab === "stakeholders") {
    pane.innerHTML = aiBox("exhibits", "e.g. Add the perspective of a regulator, or of employees") + `<div class="doc"><h2 class="doc-title">Stakeholder perspectives</h2>${(ex.stakeholders || []).map((s, i) => `
      <article class="stake">${ed(`exhibits.stakeholders.${i}.name`, s.name, "h3")}<div class="muted">${ed(`exhibits.stakeholders.${i}.role`, s.role, "span")} &middot; Influence: ${ed(`exhibits.stakeholders.${i}.influence`, s.influence, "span")}</div>
      <p><b>Interests:</b> ${ed(`exhibits.stakeholders.${i}.interests`, s.interests, "span")}</p>
      <p><b>Likely position:</b> ${ed(`exhibits.stakeholders.${i}.position`, s.position, "span")}</p>
      ${ed(`exhibits.stakeholders.${i}.quote`, s.quote, "p", "quote")}</article>`).join("")}</div>`;
  } else if (tab === "tn") {
    const total = (tn.session_plan || []).reduce((a, s) => a + (Number(s.minutes) || 0), 0);
    pane.innerHTML = aiBox("teaching_note", "e.g. Make it a 60-minute session, or add a role-play exercise") + `<div class="doc">
      <div class="tn-banner" role="note">${icon("lock")}<span>Teaching note: for instructors only. Students don't see this unless you choose to share it.</span></div>
      <h2 class="doc-title">Teaching note</h2>
      <h2>Synopsis</h2>${ed("teaching_note.synopsis", tn.synopsis)}
      <h2>Audience and positioning</h2>${ed("teaching_note.audience", tn.audience)}
      <h2>Learning objectives</h2>${edLines("teaching_note.learning_objectives", tn.learning_objectives)}
      <h2>Assignment questions</h2>${edLines("teaching_note.assignment_questions", tn.assignment_questions, true)}
      <h2>Suggested pre-reading</h2>${edLines("teaching_note.pre_reading", tn.pre_reading)}
      <h2>Session plan (${total} minutes)</h2>${(tn.session_plan || []).map((s, i) => `<h3>${ed(`teaching_note.session_plan.${i}.segment`, s.segment, "span")} &middot; ${esc(s.minutes)} min</h3>
        ${edLines(`teaching_note.session_plan.${i}.questions`, s.questions)}${ed(`teaching_note.session_plan.${i}.instructor_notes`, s.instructor_notes, "p", "muted")}`).join("")}
      <h2>Analysis and model answers</h2>${(tn.analysis || []).map((a, i) => `<h3>${ed(`teaching_note.analysis.${i}.question`, a.question, "span")}</h3>${ed(`teaching_note.analysis.${i}.model_answer`, a.model_answer)}`).join("")}
      <h2>Quantitative walkthrough</h2>${ed("teaching_note.quantitative_walkthrough", tn.quantitative_walkthrough)}
      <h2>Board plan</h2>${ed("teaching_note.board_plan", tn.board_plan)}
      <h2>Epilogue</h2>${ed("teaching_note.epilogue", tn.epilogue)}
      <h2>Assessment rubric</h2><div class="table-wrap" tabindex="0" role="region" aria-label="Assessment rubric, scrolls sideways if it is wide"><table class="ex rubric"><caption class="sr-only">Assessment rubric</caption><thead><tr><th scope="col">Criterion</th><th scope="col">Excellent</th><th scope="col">Adequate</th><th scope="col">Weak</th></tr></thead><tbody>
      ${(tn.rubric || []).map((r, i) => `<tr>${["criterion", "excellent", "adequate", "weak"].map((k) => `<td>${ed(`teaching_note.rubric.${i}.${k}`, r[k], "span")}</td>`).join("")}</tr>`).join("")}</tbody></table></div></div>`;
  } else if (tab === "materials") {
    pane.innerHTML = `<div class="m-gallery" aria-busy="true"><span class="sr-only" role="status">Loading</span>${[1, 2, 3, 4].map(() => `<div class="card"><div class="skeleton title"></div><div class="skeleton"></div><div class="skeleton short"></div></div>`).join("")}</div>`;
    drawMaterials(state.case, pane).catch((e) => { pane.innerHTML = `<div class="card"><p>${esc(e.message)}</p></div>`; });
  } else if (tab === "quality") {
    const q = p.quality || {};
    pane.innerHTML = `<div class="card quality"><div class="q-head"><div class="score-ring" aria-label="Overall score ${esc(q.overall_score ?? "unknown")} out of 100">${esc(q.overall_score ?? "–")}<span class="muted">/100</span></div>
      <div><h2>Quality check</h2><p class="muted">An automatic editorial review. Please read the case yourself before teaching it.</p></div></div>
      <ul class="q-checks">${(q.checks || []).map((c) => `<li class="check ${c.passed ? "y" : "n"}"><span class="mark">${icon(c.passed ? "check-circle" : "alert-triangle")}<span class="sr-only">${c.passed ? "Passed:" : "Needs attention:"}</span></span><div><b>${esc(c.name)}</b><div class="muted small">${esc(c.note)}</div></div></li>`).join("")}</ul>
      <h3>Faithfulness to the source</h3><p>${esc(q.source_fidelity)}</p>
      <h3>Illustrative (invented) details to be aware of</h3>${(q.illustrative_elements || []).length ? claimLegend() : ""}<ul class="claim-list">${(q.illustrative_elements || []).map((x) => `<li>${claimChip("assumption", "Illustrative")} ${esc(x)}</li>`).join("") || "<li>None reported.</li>"}</ul>
      <h3>Suggestions</h3><ul>${(q.suggestions || []).map((x) => `<li>${esc(x)}</li>`).join("")}</ul>
      ${p.models ? `<p class="small muted">Written with: ${esc([...new Set(Object.values(p.models).map((m) => `${m.provider} (${m.model})`))].join(", "))}</p>` : ""}</div>`;
  } else if (tab === "source") {
    const a = p.analysis || {};
    pane.innerHTML = `<div class="card"><h2>Source</h2><p class="muted" style="overflow-wrap:anywhere">${sourceLine(state.case.source_kind, state.case.source_ref)}</p>
      <h3>Key facts we found</h3>${claimLegend()}<ul class="claim-list">${(a.key_facts || []).map((x) => `<li>${claimChip("evidence")} ${esc(x)}</li>`).join("")}</ul>
      <h3>Figures</h3><ul class="claim-list">${(a.figures || []).map((f) => `<li>${claimChip("evidence")} <b>${esc(f.label)}:</b> ${esc(f.value)} <span class="muted small">"${esc(f.source_quote)}"</span></li>`).join("")}</ul>
      <details><summary>Full source text</summary><div class="preview" style="max-height:500px">${esc(state.case.source_text)}</div></details></div>`;
  }
  buildOutline();
  const go = $("#aiGo");
  if (go) {
    const run = async () => {
      const instr = $("#aiInstr").value.trim();
      if (!instr) return toast("Type what you'd like to change first.", true);
      if (!(await leaveEdits("The AI revision will replace your unsaved edits. Continue without saving them?"))) return;
      const nav = state.nav;
      busy(go, true, "Revising… (1-3 min)");
      try {
        const r = await api(`/api/cases/${state.case.id}/refine`, { method: "POST", json: { part: go.dataset.part, instruction: instr } });
        state.pkg[r.part] = r.value;
        toast(r.demo ? "Demo mode: no changes were made." : "Done! Your case was revised. (Earlier version saved in History.)");
        const c = await api("/api/cases/" + state.case.id); if (nav === state.nav) drawCase(c, tab);
      } catch (e) { toast(e.message, true); busy(go, false); }
    };
    go.onclick = run; $("#aiInstr").onkeydown = (e) => e.key === "Enter" && run();
  }
}

// The outline beside the case: its sections, exhibits and questions. Built from the headings that are on the page.
let outlineOff = null;
function buildOutline() {
  outlineOff?.(); outlineOff = null;
  const box = $("#outlineBox"), list = $("#outline");
  const heads = $$("#pane .doc :is(h2:not(.doc-title), .stake > h3)");
  box.hidden = heads.length < 2;
  if (box.hidden) return;
  heads.forEach((h, i) => { h.id = h.id || "o-" + i; h.tabIndex = -1; });
  list.innerHTML = heads.map((h) => `<li><button type="button" data-o="${h.id}">${esc(h.textContent.trim().replace(/\s+/g, " ").slice(0, 80))}</button></li>`).join("");
  const buttons = $$("button", list);
  buttons.forEach((b) => (b.onclick = () => {
    const h = $("#" + b.dataset.o);
    h.scrollIntoView({ behavior: reduceMotion() ? "auto" : "smooth", block: "start" });
    h.focus({ preventScroll: true });
  }));
  // The current section is the last heading that has reached the top of the screen.
  let queued = false;
  const mark = () => {
    queued = false;
    if (!box.isConnected) return outlineOff?.();
    let now = 0;
    heads.forEach((h, i) => { if (h.getBoundingClientRect().top <= 140) now = i; });
    buttons.forEach((b, i) => { if (i === now) b.setAttribute("aria-current", "location"); else b.removeAttribute("aria-current"); });
  };
  const onScroll = () => { if (!queued) { queued = true; requestAnimationFrame(mark); } };
  window.addEventListener("scroll", onScroll, { passive: true });
  outlineOff = () => window.removeEventListener("scroll", onScroll);
  mark();
}

function setPath(obj, path, value) {
  const keys = path.split("."); let o = obj;
  for (let i = 0; i < keys.length - 1; i++) { const k = /^\d+$/.test(keys[i]) ? +keys[i] : keys[i]; if (o[k] == null) o[k] = /^\d+$/.test(keys[i + 1]) ? [] : {}; o = o[k]; }
  const last = keys[keys.length - 1]; o[/^\d+$/.test(last) ? +last : last] = value;
}

async function saveEdits() {
  const pkg = structuredClone(state.pkg);
  editedFields().forEach(([path, text]) => setPath(pkg, path, text.replace(/\n{3,}/g, "\n\n").trim()));
  const b = $("#save"); busy(b, true, "Saving…");
  const nav = state.nav, tab = state.tab;
  try {
    await api("/api/cases/" + state.case.id, { method: "PUT", json: { package: pkg } });
    toast("Saved."); const c = await api("/api/cases/" + state.case.id);
    if (nav === state.nav) drawCase(c, tab);
  } catch (e) { toast(e.message, true); busy(b, false); }
}

const localUrl = (u) => (u ? u.replace(/^https?:\/\/[^/]+/, location.origin) : u);
function shareDialog() {
  const c = state.case; c.share_url = localUrl(c.share_url);
  const opt = (id, on, label, hint) => `<label class="opt"><input type="checkbox" id="${id}" ${on ? "checked" : ""}><span>${label}${hint ? ` <span class="hint">${hint}</span>` : ""}</span></label>`;
  modal(`<h2>Share with students</h2>
    <p class="muted">Students open the link in any browser. No account needed. Anyone who has the link can see the case and exhibits, and the teaching note only if you tick it. Study cards and the infographic are included only if you tick them. Role-play briefs, quiz answers and the source are never shared. Review the case first.</p>
    <p class="muted small">Turning the link off and on again creates a new link: links you have already handed out stop working.</p>
    ${opt("shOn", c.share_url, "Turn on the student link")}
    ${opt("shTn", c.share_teaching_note, "Also include the teaching note", "(only for co-instructors)")}
    ${opt("shCards", c.share_cards, "Also include the study cards", "(if you have made them)")}
    ${opt("shIg", c.share_infographic, "Also include the infographic", "(if you have made it)")}
    <div id="shLink" class="share-link"></div>
    <div class="actions"><button class="btn" id="shSave">Save</button><button class="btn ghost" data-close>Close</button></div>`);
  const show = (url) => {
    $("#shLink").innerHTML = url ? `<div class="row"><input type="text" readonly value="${esc(url)}" id="shUrl" aria-label="Student link"><button class="btn small" id="copy" style="flex:0 0 auto">${icon("copy")} Copy link</button></div><p class="small" style="margin:8px 0 0"><a href="${esc(url)}" target="_blank" rel="noopener">Preview what students see ${icon("external-link", "sm")}</a></p>` : `<p class="muted">The link is off.</p>`;
    if (url) $("#copy").onclick = () => { navigator.clipboard.writeText(url); toast("Link copied. Paste it into your LMS or email."); };
  };
  show(c.share_url);
  $("#shSave").onclick = async () => {
    const r = await api(`/api/cases/${c.id}/share`, { method: "POST", json: { enabled: $("#shOn").checked, include_teaching_note: $("#shTn").checked, include_cards: $("#shCards").checked, include_infographic: $("#shIg").checked } });
    c.share_url = localUrl(r.share_url); c.share_teaching_note = $("#shTn").checked; c.share_cards = $("#shCards").checked; c.share_infographic = $("#shIg").checked; show(c.share_url); toast(r.share_url ? "Student link is on." : "Student link turned off.");
  };
}

function downloadDialog() {
  const id = state.case.id;
  const keep = state.editing ? " download" : ""; // without it the browser warns about leaving the page
  modal(`<h2>Export</h2><p class="muted">Word files open in Microsoft Word, Google Docs and LibreOffice, so you can format them your way.</p>
    <div class="actions" style="flex-direction:column;align-items:stretch">
      <a class="btn" href="/api/cases/${id}/export?part=case"${keep}>${icon("download")} Student case + exhibits (Word)</a>
      <a class="btn ghost" href="/api/cases/${id}/export?part=tn"${keep}>${icon("download")} Teaching note only (Word)</a>
      <a class="btn ghost" href="/api/cases/${id}/export?part=all"${keep}>${icon("download")} Full package (Word)</a>
      <button class="btn ghost" id="pdf">${icon("printer")} Print or save as PDF (current tab)</button>
    </div><div class="actions"><button class="btn ghost" data-close>Close</button></div>`);
  $("#pdf").onclick = () => { closeModal(); setTimeout(() => window.print(), 200); };
}

async function moreDialog() {
  const c = state.case;
  const vs = await api(`/api/cases/${c.id}/versions`);
  modal(`<h2>History</h2><p class="muted">The first draft and the 19 newest versions are kept (fewer if your storage fills up). Restore any of them.</p>
    <div style="max-height:300px;overflow:auto">${vs.map((v, i) => `<div class="case-item"><div><b>${esc(v.note)}</b><div class="small muted">${when(v.created_at)}</div></div>${i ? `<button class="btn ghost small" data-v="${v.id}">Restore</button>` : `<span class="pill ready">Current</span>`}</div>`).join("")}</div>
    <div class="actions"><button class="btn danger small" id="delCase">${icon("trash")} Delete this case</button><button class="btn ghost" data-close>Close</button></div>`);
  $$("[data-v]").forEach((b) => (b.onclick = async () => { if (!(await leaveEdits("Restoring replaces your unsaved edits. Continue without saving them?"))) return; await api(`/api/cases/${c.id}/versions/${b.dataset.v}/restore`, { method: "POST" }); closeModal(); toast("Version restored."); viewCase(c.id); }));
  $("#delCase").onclick = () => deleteCase(c);
}

async function deleteCase(c) {
  if (!(await ask(`"${c.title}" and all its versions will be deleted. This can't be undone.`, { title: "Delete this case?", confirmLabel: "Delete case" }))) return;
  await api("/api/cases/" + c.id, { method: "DELETE" }); state.editing = false; closeModal(); toast("Case deleted."); location.hash = "#/cases";
}

/* ------------------------------------------------------------------ shared (student) view */
// #/s/<token>/<page>: one page at a time on screen, the whole case on paper.
// Progress and the student's own notes stay in this browser; nothing is sent to the server.
function remember(key, value) {
  try {
    if (value !== undefined) localStorage.setItem(key, JSON.stringify(value));
    return JSON.parse(localStorage.getItem(key)) || {};
  } catch { return value || {}; } // storage blocked: it lasts until the page is closed
}

async function viewShared(token, page) {
  if (state.student?.token !== token || !$(".student")) {
    const nav = state.nav;
    let s;
    try { s = await api("/api/shared/" + encodeURIComponent(token)); }
    catch (e) {
      if (nav !== state.nav) return;
      state.student = null;
      app.innerHTML = `<div class="student"><div class="card narrow s-gone"><h1>This link isn't working</h1><p>${esc(e.message)}</p><p class="muted">Ask your instructor to send you the link again. They may have turned it off.</p></div></div>`;
      return;
    }
    if (nav !== state.nav) return;
    drawShared(token, s);
  }
  showSharedPage(page);
}

const ANSWERS = [["choice", "What would you decide?"], ["why", "Why? Use facts and figures from the case"], ["risk", "What could go wrong, and what would you do then?"]];

function drawShared(token, s) {
  const n = s.narrative || {}, ex = s.exhibits || {}, tn = s.teaching_note;
  const sections = n.sections || [], exhibits = ex.exhibits || [], people = ex.stakeholders || [];
  const words = [n.opening, ...sections.map((x) => x.body), n.closing].join(" ").split(/\s+/).filter(Boolean).length;
  const key = "casewright:" + token;
  const saved = { seen: [], known: [], answers: {}, ...remember(key) };
  const save = () => remember(key, saved);
  const firstVisit = !saved.privacySeen;
  saved.privacySeen = true; save(); // the note is open the first time and folded away afterwards

  const pages = [
    ["start", "Overview", ""],
    ["case", "Case", `Read the story. About ${Math.max(1, Math.round(words / 200))} min.`,
      `${sections.length > 1 ? `<nav class="chips jump no-print" aria-label="On this page">${sections.map((x, i) => `<button class="chip" data-jump="${i}">${esc(x.heading)}</button>`).join("")}<button class="chip" data-jump="end">The Decision</button></nav>` : ""}
       ${para(n.opening)}${sections.map((x, i) => `<h2 id="sec-${i}">${esc(x.heading)}</h2>${para(x.body)}`).join("")}<h2 id="sec-end">The Decision</h2>${para(n.closing)}`],
    exhibits.length && ["exhibits", "Exhibits", "The numbers. Select a column heading to sort.",
      exhibits.map((e, i) => `<h2>Exhibit ${i + 1}: ${esc(e.title)}</h2><div class="table-wrap tall" tabindex="0" role="region" aria-label="Exhibit ${i + 1}, scrolls sideways if it is wide"><table class="ex"><caption class="sr-only">Exhibit ${i + 1}: ${esc(e.title)}</caption><thead><tr>${(e.columns || []).map((h, j) => `<th scope="col"${numericCol(e, j) ? ` class="num"` : ""}><button class="sort" type="button" data-sort><span>${esc(h)}</span>${icon("arrow-up-down", "sm s-both")}${icon("arrow-up", "sm s-asc")}${icon("arrow-down", "sm s-desc")}</button></th>`).join("")}</tr></thead><tbody>${(e.rows || []).map((r) => `<tr>${(e.columns || []).map((_, j) => `<td${numericCol(e, j) ? ` class="num"` : ""}>${esc(r[j] ?? "")}</td>`).join("")}</tr>`).join("")}</tbody></table></div>${e.note ? `<div class="ex-note">Note: ${esc(e.note)}</div>` : ""}<div class="ex-note">Source: ${esc(e.source)}</div>`).join("")],
    people.length && ["people", "Stakeholders", "Who is affected. Open each one to hear their side.",
      `<h2>Exhibit ${exhibits.length + 1}: Stakeholder perspectives</h2>${people.map((x) => `<details class="stake-card"><summary>${esc(x.name)} <span class="muted small">${esc(x.role)}</span></summary><p>${esc(x.interests)}</p><p class="quote">${esc(x.quote)}</p></details>`).join("")}`],
    s.infographic && ["infographic", "Infographic", "The case at a glance.",
      `<h2>Infographic</h2><div id="sharedInfographic">${(s.infographic.panels || []).map((p) => `<h3>${esc(p.title)}</h3><ul>${(p.items || []).map((x) => `<li><b>${esc(x.label)}</b> ${esc([x.value, x.detail].filter(Boolean).join(": "))}</li>`).join("")}</ul>`).join("")}</div>`],
    s.cards && ["cards", "Study cards", "Test yourself and mark what you know.", `<h2>Study cards</h2><div id="sharedCards"></div>`],
    ["decide", "Your decision", "Take a position before class.",
      `<div class="no-print"><h2>Your decision</h2><p class="muted">Saved only in this browser, never sent to your instructor. Copy it to bring it to class.</p>
       ${ANSWERS.map(([k, label]) => `<div class="field"><label for="a_${k}">${label}</label><textarea id="a_${k}" data-answer="${k}" rows="4">${esc(saved.answers[k] || "")}</textarea></div>`).join("")}
       <div class="actions"><button class="btn small" id="copyAnswer">${icon("copy")} Copy my answer</button></div></div>`],
    tn && ["note", "Teaching note", "For instructors.", sharedTeachingNote(tn)],
  ].filter(Boolean);
  const privacy = `Your progress, your study-card marks and your decision notes are saved only in this browser. They are never sent to your instructor or to Casewright.`;
  pages[0][3] = `<h2 class="no-print">How to work through this case</h2>
    <ol class="s-cards no-print">${pages.slice(1).map(([k, title, about]) => `<li><a href="#/s/${esc(token)}/${k}" data-p="${k}"><b>${title}</b>${icon("check-circle", "seen-ic")}<span class="muted small">${about}</span></a></li>`).join("")}</ol>
    ${firstVisit ? `<div class="s-privacy no-print" role="note">${icon("lock")}<p><b>Your notes stay with you.</b> ${privacy}</p></div>`
      : `<details class="s-privacy no-print"><summary>${icon("lock")} Privacy: what stays on this device</summary><p>${privacy}</p></details>`}`;

  state.student = { token, saved, save, pages, infographic: s.infographic };
  app.innerHTML = `<div class="student" data-page="start">
    <header class="s-head">
      <div class="s-brand no-print"><span class="logo" aria-hidden="true">C</span><span>Casewright</span></div>
      <h1>${esc(s.blueprint?.title || s.title)}</h1>${s.blueprint?.subtitle ? `<p class="s-sub">${esc(s.blueprint.subtitle)}</p>` : ""}
    </header>
    <div class="s-top no-print">
      <div class="s-meta"><p class="small muted s-count" role="status"></p>
        <div class="progress s-meter" role="progressbar" aria-label="Pages visited" aria-valuemin="0" aria-valuemax="100"><div class="s-bar"></div></div></div>
      <nav class="tabs s-nav" aria-label="Case pages">${pages.map(([k, title]) => `<a href="#/s/${esc(token)}/${k}" data-p="${k}">${title}${icon("check-circle", "sm seen-ic")}</a>`).join("")}</nav>
    </div>
    <div class="doc s-doc">
      <div class="disclaimer">Prepared by ${esc(s.author)}${s.institution ? ", " + esc(s.institution) : ""}. This case was developed solely as the basis for class discussion.</div>
      ${pages.map(([k, , , body]) => `<section class="s-page" data-p="${k}">${body}</section>`).join("")}
    </div>
    <nav class="pager no-print" aria-label="Previous and next page"></nav>
    <p class="s-foot no-print muted small"><button class="linkbtn" id="printShared" type="button">${icon("printer", "sm")} Print or save the whole case as PDF</button> &middot; Made with Casewright</p></div>`;

  if (s.cards) cardViewer($("#sharedCards"), s.cards, { known: saved.known, save });
  $$("[data-answer]").forEach((t) => (t.oninput = () => { saved.answers[t.dataset.answer] = t.value; save(); }));
  $$("[data-sort]").forEach((b) => (b.onclick = () => sortTable(b.closest("th"))));
  $$("[data-jump]").forEach((b) => (b.onclick = () => $("#sec-" + b.dataset.jump).scrollIntoView({ behavior: reduceMotion() ? "auto" : "smooth" })));
  $("#copyAnswer").onclick = async () => {
    const text = ANSWERS.map(([k, label]) => `${label}\n${saved.answers[k] || "-"}`).join("\n\n");
    try { await navigator.clipboard.writeText(text); toast("Copied."); }
    catch { toast("Couldn't copy. Select the text and copy it yourself.", true); }
  };
  $("#printShared").onclick = () => window.print();
}

function showSharedPage(page) {
  const { token, saved, save, pages, infographic: drawing } = state.student;
  const i = Math.max(0, pages.findIndex(([k]) => k === page)), key = pages[i][0];
  if (!saved.seen.includes(key)) { saved.seen.push(key); save(); }
  const seen = pages.filter(([k]) => saved.seen.includes(k)).length;
  $$(".s-page").forEach((el) => el.classList.toggle("on", el.dataset.p === key));
  $$(".s-nav a, .s-cards a").forEach((a) => {
    a.classList.toggle("on", a.dataset.p === key);
    a.classList.toggle("seen", saved.seen.includes(a.dataset.p));
    if (a.dataset.p === key) a.setAttribute("aria-current", "page"); else a.removeAttribute("aria-current");
  });
  showTab($(".s-nav a.on"));
  $(".student").dataset.page = key;
  const pct = Math.round((seen / pages.length) * 100);
  $(".s-bar").style.width = pct + "%";
  $(".s-meter").setAttribute?.("aria-valuenow", String(pct));
  $(".s-count").textContent = `Page ${i + 1} of ${pages.length} · ${seen} visited`;
  const link = (p, cls, dir, inner) => (p ? `<a class="btn ${cls} pg" href="#/s/${esc(token)}/${p[0]}">${inner(`<span class="pg-text"><small>${dir}</small><b>${esc(p[1])}</b></span>`)}</a>` : "<span></span>");
  $(".pager").innerHTML = link(pages[i - 1], "ghost", "Previous", (t) => icon("arrow-left") + t) + link(pages[i + 1], "", "Next", (t) => t + icon("arrow-right"));
  // Drawn when first opened: the drawing library cannot measure text on a hidden page.
  if (key === "infographic" && !state.student.drawn) {
    state.student.drawn = true;
    infographic($("#sharedInfographic"), drawing).catch((e) => toast(e.message, true));
  }
}

// Ascending, descending, then the order the author chose. The arrow icons follow aria-sort in CSS.
function sortTable(th) {
  const body = th.closest("table").tBodies[0], col = th.cellIndex;
  body.original ||= [...body.rows];
  const next = { ascending: "descending", descending: "none" }[th.getAttribute("aria-sort")] || "ascending";
  $$("th", th.parentElement).forEach((h) => h.removeAttribute("aria-sort"));
  const text = (r) => r.cells[col].textContent, num = (r) => parseFloat(text(r).replace(/[^\d.-]/g, ""));
  const order = (a, b) => (Number.isNaN(num(a)) || Number.isNaN(num(b)) ? text(a).localeCompare(text(b), undefined, { numeric: true }) : num(a) - num(b));
  const rows = [...body.original];
  if (next !== "none") { th.setAttribute("aria-sort", next); rows.sort((a, b) => (next === "ascending" ? order(a, b) : order(b, a))); }
  body.append(...rows);
  announce(next === "none" ? "Original order" : `Sorted ${next}: ${String(th.textContent || "").trim()}`);
}

// The same parts as the Word export of the teaching note.
function sharedTeachingNote(tn) {
  const list = (a, tag = "ul") => ((a || []).length ? `<${tag}>${a.map((x) => `<li>${esc(x)}</li>`).join("")}</${tag}>` : "");
  const section = (title, body) => (body ? `<h2>${title}</h2>${body}` : "");
  const text = (t) => (t ? para(t) : "");
  return `<h2 class="doc-title" style="margin-top:2em">Teaching note</h2>
    ${section("Synopsis", text(tn.synopsis))}
    ${section("Audience and positioning", text(tn.audience))}
    ${section("Learning objectives", list(tn.learning_objectives))}
    ${section("Assignment questions", list(tn.assignment_questions, "ol"))}
    ${section("Suggested pre-reading", list(tn.pre_reading))}
    ${section("Session plan", (tn.session_plan || []).map((x) => `<h3>${esc(x.segment)} (${esc(x.minutes)} min)</h3>${list(x.questions)}${text(x.instructor_notes)}`).join(""))}
    ${section("Analysis and model answers", (tn.analysis || []).map((a) => `<h3>${esc(a.question)}</h3>${text(a.model_answer)}`).join(""))}
    ${section("Quantitative walkthrough", text(tn.quantitative_walkthrough))}
    ${section("Board plan", text(tn.board_plan))}
    ${section("Epilogue", text(tn.epilogue))}
    ${section("Assessment rubric", (tn.rubric || []).length ? `<div class="table-wrap" tabindex="0" role="region" aria-label="Assessment rubric, scrolls sideways if it is wide"><table class="ex rubric"><caption class="sr-only">Assessment rubric</caption><thead><tr><th scope="col">Criterion</th><th scope="col">Excellent</th><th scope="col">Adequate</th><th scope="col">Weak</th></tr></thead><tbody>${tn.rubric.map((r) => `<tr>${["criterion", "excellent", "adequate", "weak"].map((k) => `<td>${esc(r[k])}</td>`).join("")}</tr>`).join("")}</tbody></table></div>` : "")}`;
}
const para = (t) => String(t || "").split(/\n\n+/).map((x) => `<p>${esc(x)}</p>`).join("");

/* ------------------------------------------------------------------ Method 2: monitor */
async function viewMonitor() {
  const nav = state.nav;
  await loadStatus();
  const [wls, events] = await Promise.all([api("/api/watchlists"), api("/api/events?status=new")]);
  if (nav !== state.nav) return;
  const next = state.status.next_scan ? when(state.status.next_scan) : null;
  app.innerHTML = `${hero("Case ideas", { sub: `Casewright checks the news every ${state.status.scan_hours} hours for events that would make strong cases${next ? ` (next check: ${next})` : ""}.`, after: `<div class="hero-actions"><button class="btn" id="newW" type="button">${icon("plus")} New watchlist</button></div>` })}
    <section class="card" aria-labelledby="h-wl"><h2 id="h-wl">Your watchlists</h2>
      ${wls.length ? wls.map((w) => `<div class="case-item"><div><b>${esc(w.name)}</b> ${w.active ? "" : `<span class="pill neutral">${icon("pause")}Paused</span>`}
        <div class="chips">${[...w.industries, ...w.keywords].map((x) => `<span class="chip">${esc(x)}</span>`).join("")}</div>
        <div class="small muted">Only ideas scoring ${w.min_score} or more · last checked ${w.last_scan ? when(w.last_scan) : "never"} · ${w.new_events} new</div></div>
        <div class="toolbar"><button class="btn small" data-scan="${esc(w.id)}" type="button">${icon("refresh")} Check now</button><button class="btn ghost small" data-edit="${esc(w.id)}" type="button">${icon("edit")} Edit</button></div></div>`).join("")
        : `<div class="empty">${icon("lightbulb")}<h3>No watchlists yet</h3><p>A watchlist tells Casewright which industries and topics you teach. Create one and new case ideas will appear here.</p><button class="btn" id="newW2" type="button">Create a watchlist</button></div>`}
    </section>
    <section class="card" aria-labelledby="evTitle"><div class="case-head"><h2 id="evTitle">New case ideas</h2>
      <div class="segmented" role="group" aria-label="Show ideas"><button type="button" id="showNew" aria-pressed="true">New</button><button type="button" id="showDis" aria-pressed="false">Dismissed</button></div></div>
      ${aiNotice()}<p class="small muted" id="evCount" role="status"></p><div id="events"></div></section>`;
  drawEvents(events);
  $("#newW").onclick = () => watchDialog();
  if ($("#newW2")) $("#newW2").onclick = () => watchDialog();
  $$("[data-edit]").forEach((b) => (b.onclick = () => watchDialog(wls.find((w) => w.id === b.dataset.edit))));
  $$("[data-scan]").forEach((b) => (b.onclick = async () => {
    busy(b, true, "Checking news…");
    try { const r = await api(`/api/watchlists/${b.dataset.scan}/scan`, { method: "POST" }); toast(r.flagged ? `Found ${r.flagged} new idea${r.flagged === 1 ? "" : "s"}.` : "No new ideas right now. We'll keep checking."); viewMonitor(); }
    catch (e) { toast(e.message, true); busy(b, false); }
  }));
  const show = async (dismissed) => {
    $("#showNew").setAttribute("aria-pressed", String(!dismissed)); $("#showDis").setAttribute("aria-pressed", String(dismissed));
    $("#evTitle").textContent = dismissed ? "Dismissed ideas" : "New case ideas";
    drawEvents(await api("/api/events?status=" + (dismissed ? "dismissed" : "new")), dismissed);
  };
  $("#showNew").onclick = () => show(false);
  $("#showDis").onclick = () => show(true);
}

function drawEvents(events, dismissed = false) {
  $("#evCount").textContent = events.length ? `${events.length} idea${events.length === 1 ? "" : "s"}, best fit first.` : "";
  $("#events").innerHTML = events.length ? [...events].sort((a, b) => (b.score || 0) - (a.score || 0)).map((e) => `<article class="event">
      <div class="score ${e.score >= 75 ? "hi" : ""}" aria-hidden="true">${esc(e.score)}</div>
      <div><h3>${safeUrl(e.url) ? `<a href="${esc(e.url)}" target="_blank" rel="noopener noreferrer">${esc(e.title)}<span class="sr-only"> (opens in a new tab)</span></a>` : esc(e.title)}</h3>
        ${meter("Fit", e.score, "how well this event would work as a case")}
        <div class="small muted">${esc(e.source || "")} ${e.published ? "· " + esc(e.published) : ""} · ${esc(e.watchlist || "")}</div>
        <p><b>Possible dilemma:</b> ${esc(e.dilemma)}</p><p class="small muted">${esc(e.rationale)}</p></div>
      <div class="acts"><button class="btn small" data-draft="${esc(e.id)}" type="button">Write this case</button>${dismissed ? "" : `<button class="btn ghost small" data-dis="${esc(e.id)}" type="button">Not interested</button>`}</div></article>`).join("")
    : `<div class="empty">${icon("lightbulb")}<h3>${dismissed ? "Nothing dismissed" : "No new ideas yet"}</h3><p>${dismissed ? "Ideas you mark as not interesting are listed here." : "Press <b>Check now</b> on a watchlist, or wait for the next automatic check."}</p></div>`;
  $$("[data-dis]").forEach((b) => (b.onclick = async () => {
    busy(b, true, "Dismissing…");
    try { await api(`/api/events/${b.dataset.dis}/dismiss`, { method: "POST" }); b.closest(".event").remove(); toast("Idea dismissed. Find it under Dismissed."); }
    catch (e) { toast(e.message, true); busy(b, false); }
  }));
  $$("[data-draft]").forEach((b) => (b.onclick = () => draftEvent(b)));
}

function watchDialog(w) {
  const v = w || { name: "", industries: [], keywords: [], regions: [], feeds: [], min_score: 60, active: true };
  modal(`<h2 id="wTitle">${w ? "Edit" : "New"} watchlist</h2>
    <div id="werr" class="callout danger" role="alert" tabindex="-1" hidden></div>
    <div class="field"><label for="wn">Name</label><input type="text" id="wn" value="${esc(v.name)}" placeholder="e.g. Indian retail and consumer brands" aria-describedby="wn-err">${errSlot("wn")}</div>
    <div class="field"><label for="wi">Industries <span class="hint">(separate with commas)</span></label><input type="text" id="wi" value="${esc(v.industries.join(", "))}" placeholder="Retail, FMCG, Fintech" aria-describedby="wi-hint wi-err"><div class="hint" id="wi-hint">Add at least one industry or one keyword.</div>${errSlot("wi")}</div>
    <div class="field"><label for="wk">Keywords or company names <span class="hint">(separate with commas)</span></label><input type="text" id="wk" value="${esc(v.keywords.join(", "))}" placeholder="customer loyalty, acquisition, Tata, layoffs"></div>
    <div class="field"><label for="wr">Countries or regions <span class="hint">(optional)</span></label><input type="text" id="wr" value="${esc(v.regions.join(", "))}" placeholder="India"></div>
    <div class="field"><label for="ws">Only alert me for ideas scoring at least <b id="wsv" class="tnum">${v.min_score}</b> out of 100</label><input type="range" id="ws" min="30" max="90" step="5" value="${v.min_score}"></div>
    <details><summary>Advanced: extra news feeds (RSS)</summary><div class="field"><label for="wf" class="sr-only">RSS feed addresses</label><textarea id="wf" rows="3" placeholder="One RSS feed address per line" aria-describedby="wf-err">${esc(v.feeds.join("\n"))}</textarea>${errSlot("wf")}</div></details>
    <label class="check-row"><input type="checkbox" id="wa" ${v.active ? "checked" : ""}> Active: check the news automatically</label>
    <div class="actions"><button class="btn" id="wsave" type="button">Save watchlist</button><button class="btn ghost" data-close type="button">Cancel</button>${w ? `<button class="btn quiet danger" id="wdel" type="button">${icon("trash")} Delete…</button>` : ""}</div>`);
  $("#ws").oninput = () => ($("#wsv").textContent = $("#ws").value);
  const list = (id) => $(id).value.split(/[,\n]/).map((x) => x.trim()).filter(Boolean);
  $("#wsave").onclick = async () => {
    const problems = [];
    const check = (id, msg) => { setErr(id, msg); if (msg) problems.push(id); };
    check("wn", $("#wn").value.trim() ? "" : "Give the watchlist a name, so you can tell your lists apart.");
    check("wi", list("#wi").length || list("#wk").length ? "" : "Add at least one industry or keyword to watch.");
    check("wf", list("#wf").every((u) => /^https?:\/\/\S+$/i.test(u)) ? "" : "Each feed address must start with http:// or https://, one per line.");
    if (problems.length) { $("#" + problems[0])?.focus?.(); return; }
    const body = { name: $("#wn").value.trim(), industries: list("#wi"), keywords: list("#wk"), regions: list("#wr"), feeds: list("#wf"), min_score: +$("#ws").value, active: $("#wa").checked };
    const b = $("#wsave"); busy(b, true, "Saving…");
    try {
      if (w) await api("/api/watchlists/" + w.id, { method: "PUT", json: body });
      else await api("/api/watchlists", { method: "POST", json: body });
      state.watchCount = null;
      closeModal(); toast(w ? "Watchlist updated." : "Watchlist created. Press Check now to see ideas straight away."); viewMonitor();
    } catch (e) { busy(b, false); const box = $("#werr"); box.hidden = false; box.textContent = e.message; box.focus?.(); }
  };
  if (w) $("#wdel").onclick = async () => {
    if (!(await ask(`"${w.name}" will stop checking the news. Ideas already found stay in your list.`, { title: "Delete this watchlist?", confirmLabel: "Delete watchlist" }))) return;
    await api("/api/watchlists/" + w.id, { method: "DELETE" }); state.watchCount = null; closeModal(); toast("Watchlist deleted."); viewMonitor();
  };
}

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
      <a class="btn ghost" href="#/privacy">Read the privacy notice</a></section>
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

router();
