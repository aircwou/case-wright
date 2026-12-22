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
const icon = (name, cls = "") => `<svg class="icon${cls ? " " + cls : ""}" aria-hidden="true"><use href="/static/shared/icons.svg#i-${name}"/></svg>`;
// ui.js may not be loaded (tests, or a failed script): everything that needs it has a plain fallback.
const ui = () => (typeof UI !== "undefined" ? UI : null);
const announce = (msg) => { try { ui()?.announce?.(msg); } catch { /* the page still works without it */ } };
// Small things kept in this browser only. Storage can be blocked or full, so every call is safe to ignore.
const store = {
  get(k) { try { return JSON.parse(localStorage.getItem("cw:" + k)); } catch { return null; } },
  set(k, v) { try { localStorage.setItem("cw:" + k, JSON.stringify(v)); return true; } catch { return false; } },
  del(k) { try { localStorage.removeItem("cw:" + k); } catch { /* ignore */ } },
};
// What went wrong, in words a teacher can act on. Whole words only ("generate" is not "rate", "already" is not "read").
// With `keep`, a message that matches nothing is returned as it came; otherwise a general sentence is.
function friendlyError(err, keep = false) {
  const e = String(err || "");
  if (/\b(429|rate[ _-]?limit\w*|quota|limit|busy|overload\w*|capacity|unavailable|50[234])\b/i.test(e)) return "The AI service was too busy, or it reached its limit. This usually clears within a few minutes.";
  if (/\b(timed? ?out|too long)\b/i.test(e)) return "An AI service took too long to answer.";
  if (/\b(paywall\w*|blocked|forbidden|403|could not read|cannot read|fetch\w*|extract\w*|too short|empty)\b/i.test(e)) return "Casewright could not read enough from the source you gave it.";
  if (/\b(api key|auth\w*|credential\w*|provider|not set up|not configured)\b/i.test(e)) return "No AI service is available right now.";
  return keep && e ? e : "Something went wrong while the case was being written.";
}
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
