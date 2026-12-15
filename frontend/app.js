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

// The page heading, the same on every screen. Callers escape what they pass in.
const hero = (title, { before = "", sub = "", after = "" } = {}) =>
  `<header class="page-hero no-print">${before}<h1>${title}</h1>${sub ? `<p>${sub}</p>` : ""}${after}</header>`;

/* ------------------------------------------------------------------ router */
const routes = [
  [/^#\/login$/, viewLogin, true], [/^#\/register(?:\/([^/]+))?$/, viewRegister, true], [/^#\/s\/([^/]+)(?:\/(\w+))?$/, viewShared, true],
  [/^#\/privacy$/, viewPrivacy, true],
  // Case Arena: students and the classroom projector have no account, so these are public.
  [/^#\/arena\/(\w+)\/screen\?k=(\w+)$/, (id, k) => Arena.viewScreen(id, k), true], [/^#\/play(?:\/(\w*))?$/, (code) => Arena.viewPlay(code), true],
  [/^#\/arena$/, () => Arena.viewGames()], [/^#\/arena\/(\w+)\/rankings$/, (id) => Arena.viewRankings(id)],
  [/^#\/case\/(\w+)\/arena$/, (id) => Arena.viewSetup(id)], [/^#\/arena\/(\w+)$/, (id) => Arena.viewHost(id)],
  [/^#\/?$/, viewHome], [/^#\/new$/, viewNew], [/^#\/cases$/, viewCases], [/^#\/case\/(\w+)(?:\/(\w+))?$/, viewCase],
  [/^#\/materials(?:\/([\w]+))?$/, (id) => viewMaterials(id)], [/^#\/monitor$/, viewMonitor], [/^#\/inbox$/, viewInbox], [/^#\/settings$/, viewSettings],
  [/^#\/help(?:\/([\w-]+))?$/, viewHelp],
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
    $("#topbar").classList.toggle("locked", locked);
    $("#adminLink").hidden = state.me?.role !== "admin";
    const bare = h.startsWith("#/s/") || h.startsWith("#/play") || /^#\/arena\/\w+\/screen/.test(h); // student and projector pages
    $("#topbar").hidden = !state.me || bare;
    $("#demoBanner").hidden = !state.status.demo_mode || !state.me || bare;
    if (state.me) { $("#username").textContent = state.me.name; updateUnread(); }
    const at = h.startsWith("#/case/") ? "#/cases" : h; // a single case belongs to My cases
    $$("#nav a").forEach((a) => a.classList.toggle("active", at.startsWith(a.getAttribute("href")) && (a.getAttribute("href") !== "#/" || h === "#/" || h === "")));
    $("#nav").classList.remove("open");
    window.scrollTo(0, 0);
    try { await fn(...m.slice(1)); } catch (e) { app.innerHTML = `${hero("Sorry, that didn't work")}<div class="card"><p>${esc(e.message)}</p><a class="btn" href="#/">Go home</a></div>`; }
    const h1 = app.querySelector?.("h1");
    if (h1) document.title = h1.textContent + " · Casewright";
    app.focus({ preventScroll: true });
    return;
  }
  location.hash = "#/";
}
window.addEventListener("hashchange", () => {
  // Back button or typed address. Staying: restore the address without redrawing (pushing undoes a Back).
  if (!discardEdits()) return history.pushState(null, "", state.hash);
  router();
});
window.addEventListener("beforeunload", (e) => { if (unsaved()) { e.preventDefault(); e.returnValue = ""; } });
// Links ask before the address changes. A link to the page already shown changes no address, so redraw it here
// (New case during the wizard).
document.addEventListener("click", (e) => {
  const a = e.target.closest?.('a[href^="#/"]');
  if (!a || a.target || e.defaultPrevented || e.button || e.ctrlKey || e.metaKey || e.shiftKey) return;
  const same = a.getAttribute("href") === location.hash;
  if (!same && !unsaved()) return;
  if (!discardEdits()) return e.preventDefault();
  if (same) { e.preventDefault(); router(); }
});
$("#skip").onclick = () => app.focus();
$("#menuBtn").onclick = () => $("#nav").classList.toggle("open");
$("#logout").onclick = $("#logout2").onclick = async (e) => { e.preventDefault(); if (!discardEdits()) return; await api("/api/auth/logout", { method: "POST" }); state.me = null; state.wizard = null; location.hash = "#/login"; };

async function updateUnread() {
  try { const me = await api("/api/me"); if (!state.me) return; state.me = me; $("#adminLink").hidden = me.role !== "admin"; const b = $("#unread"); b.hidden = !me.unread; b.textContent = me.unread; } catch {}
}

/* ------------------------------------------------------------------ auth */
function authShell(form) {
  return `<div class="panel-wrap landing"><div class="panel auth-wrap">
    <div>
      <div class="brand"><span class="logo">C</span> Casewright</div>
      <h1>Teaching cases from today's news, in minutes.</h1>
      <p class="lead">Casewright reads an article, report or your own spoken idea and writes a complete, decision-focused case package for your class.</p>
      <ul>
        <li><b>Case narrative</b> with a protagonist and a real dilemma</li>
        <li><b>Stakeholder perspectives</b> and <b>quantitative exhibits</b></li>
        <li><b>Teaching note</b> with session plan, model answers and rubric</li>
        <li><b>Case ideas</b> found for you every 6 hours and sent by email</li>
      </ul>
    </div>
    <div class="card">${form}</div></div></div>`;
}

function viewLogin() {
  app.innerHTML = authShell(`<h2>Sign in</h2>
    <form id="f"><div class="field"><label for="em">Email</label><input id="em" type="email" required autocomplete="email"></div>
    <div class="field"><label for="pw">Password</label><input id="pw" type="password" required autocomplete="current-password"></div>
    <button class="btn big block">Sign in</button></form>
    <p class="muted small" style="margin-top:12px">Forgot your password? Ask your administrator for a temporary one.</p>
    ${state.status.registration === "closed" ? `<p class="muted" style="margin-top:16px">New accounts are not open. Ask your administrator.</p>` : `<p class="muted" style="margin-top:16px">New here? <a href="#/register">Create an account</a></p>`}`);
  $("#f").onsubmit = async (e) => {
    e.preventDefault(); const b = $("#f button"); busy(b, true, "Signing in…");
    try { await api("/api/auth/login", { method: "POST", json: { email: $("#em").value, password: $("#pw").value } }); state.me = null; location.hash = state.next || "#/"; state.next = null; }
    catch (err) { toast(err.message, true); busy(b, false); }
  };
}

async function viewRegister(code) {
  const nav = state.nav;
  await loadStatus();
  if (nav !== state.nav) return;
  const mode = state.status.registration || "open";
  let invite = "";
  try { invite = decodeURIComponent(code || ""); } catch {}
  if (mode === "closed") {
    app.innerHTML = authShell(`<h2>Registration is closed</h2><p>New accounts can't be created at the moment. Ask your administrator.</p>
      <p><a href="#/login">Sign in</a></p>`);
    return;
  }
  const askInvite = mode === "invite" || mode === "domain" || !!invite;
  app.innerHTML = authShell(`<h2>Create your account</h2>
    <form id="f">${askInvite ? `<div class="field"><label for="iv">Invitation code <span class="hint">${mode === "domain" ? "(not needed if your institution's email address is approved)" : "(from your administrator)"}</span></label><input id="iv" type="text" maxlength="200" autocomplete="off" value="${esc(invite)}" ${mode === "invite" ? "required" : ""}></div>` : ""}
    <div class="field"><label for="nm">Your name</label><input id="nm" type="text" maxlength="120" required placeholder="Prof. A. Sharma" autocomplete="name"></div>
    <div class="field"><label for="in">Institution <span class="hint">(optional)</span></label><input id="in" type="text" maxlength="200"></div>
    <div class="field"><label for="em">Email</label><input id="em" type="email" maxlength="200" required autocomplete="email"></div>
    <div class="field"><label for="pw">Password <span class="hint">(at least 8 characters, not a common one)</span></label><input id="pw" type="password" minlength="8" maxlength="200" required autocomplete="new-password"></div>
    <button class="btn big block">Create account</button></form>
    <p class="muted small" style="margin-top:12px">See the <a href="#/privacy" target="_blank">privacy notice</a> for what is stored and who receives it.</p>
    <p class="muted">Already registered? <a href="#/login">Sign in</a></p>`);
  $("#f").onsubmit = async (e) => {
    e.preventDefault(); const b = $("#f button"); busy(b, true, "Creating…");
    const body = { name: $("#nm").value, institution: $("#in").value, email: $("#em").value, password: $("#pw").value };
    if (askInvite) body.invite_code = $("#iv").value.trim();
    try {
      await api("/api/auth/register", { method: "POST", json: body });
      state.me = null; location.hash = "#/"; setTimeout(() => toast("Welcome to Casewright!"), 300);
    } catch (err) { toast(err.message, true); busy(b, false); }
  };
}

/* ------------------------------------------------------------------ home */
async function viewHome() {
  const nav = state.nav;
  const [cases, events] = await Promise.all([api("/api/cases"), api("/api/events?status=new")]);
  if (nav !== state.nav) return;
  const first = state.me.name.split(" ").filter((w) => !/^(prof|dr|mr|ms|mrs)\.?$/i.test(w))[0] || state.me.name;
  app.innerHTML = `
    ${hero(`Hello, ${esc(first)}`)}
    <div class="choices">
      <div class="card"><h2>Write a case from a source</h2>
        <p class="muted">Paste a news link, upload a PDF or Word file, or simply speak about a business situation. Casewright writes the full case package.</p>
        <a class="btn big" href="#/new">Create a new case</a></div>
      <div class="card"><h2>Find case ideas automatically</h2>
        <p class="muted">Tell Casewright the industries and topics you teach. It checks the news every ${state.status.scan_hours || 6} hours and emails you the best case-worthy events.</p>
        <a class="btn big ghost" href="#/monitor">${events.length ? `See ${events.length} new idea${events.length > 1 ? "s" : ""}` : "Set up case ideas"}</a></div>
    </div>
    <div class="card"><div class="case-head"><h2>Recent cases</h2><a href="#/cases">View all</a></div>
      ${cases.length ? cases.slice(0, 6).map(caseRow).join("") : `<div class="empty"><p>You haven't created a case yet.</p><a class="btn" href="#/new">Create your first case</a> &nbsp; <a href="#/help/quick-start">Read the 3-minute guide</a></div>`}
    </div>`;
  stopPoll();
  if (cases.some((c) => c.status === "running" || c.status === "queued")) refreshHome(nav);
}

function refreshHome(nav) {
  schedulePoll(() => viewHome().catch(() => { if (nav === state.nav) refreshHome(nav); }), 5000);
}

const STATUS_LABEL = { ready: "Ready", running: "Writing…", queued: "Waiting", failed: "Needs attention" };
function caseRow(c) {
  const ctx = c.context || {};
  return `<div class="case-item"><div><a href="#/case/${c.id}">${esc(c.title)}</a>
    <div class="small muted">${esc([ctx.industry, ctx.function, ctx.geography].filter(Boolean).join(" · "))} · updated ${when(c.updated_at)}</div>
    ${c.notice && (c.status === "queued" || c.status === "running") ? `<div class="small muted">${esc(localTimes(c.notice))}</div>` : ""}</div>
    <span class="pill ${c.status}">${STATUS_LABEL[c.status] || c.status}${c.status === "running" ? " " + c.progress + "%" : ""}</span></div>`;
}

async function viewCases() {
  const cases = await api("/api/cases");
  app.innerHTML = `${hero("My cases", { after: `<a class="btn" href="#/new">+ New case</a>` })}
    <div class="card">${cases.length ? `<input type="text" id="q" placeholder="Search your cases…" style="margin-bottom:10px"><div id="list"></div>` : `<div class="empty"><p>No cases yet.</p><a class="btn" href="#/new">Create your first case</a></div>`}</div>`;
  if (!cases.length) return;
  const draw = () => { const q = $("#q").value.toLowerCase(); $("#list").innerHTML = cases.filter((c) => (c.title + JSON.stringify(c.context)).toLowerCase().includes(q)).map(caseRow).join("") || `<p class="muted">No match.</p>`; };
  $("#q").oninput = draw; draw();
}

/* ------------------------------------------------------------------ Method 1 wizard */
function steps(n) {
  const names = ["Choose your source", "Check the context", "Write the case"];
  return `<div class="steps">${names.map((s, i) => `<div class="step ${i + 1 === n ? "on" : i + 1 < n ? "done" : ""}"><b>${i + 1 < n ? "✓" : i + 1}</b>${s}</div>`).join("")}</div>`;
}

async function viewNew() {
  const nav = state.nav;
  await loadStatus();
  if (nav !== state.nav) return;
  // What was typed survives a look at another page; "Start over" drops it.
  if (state.wizard?.owner !== state.me.id) state.wizard = { owner: state.me.id, kind: "url" };
  if (state.wizard.step === 2) drawContextStep(); else drawSourceStep();
}

const startOver = () => { state.wizard = null; viewNew(); };

// An optional extra under the usual choices: a topic in, three case ideas from the latest news out.
function ideasBox() {
  const w = state.wizard;
  return `<div class="card" id="ideaBox">
    <h2>Not sure what to write about?</h2>
    <p class="muted">Type a topic. We read the latest business news about it and suggest three cases you could write. Choose one to carry on, or ignore this and use a source above.</p>
    <div class="row"><div class="field"><label for="topic">Topic</label>
      <input id="topic" type="text" maxlength="160" placeholder="e.g. quick commerce, electric two-wheelers, airline pricing" value="${esc(w.topic || "")}"></div>
      <div class="field"><label for="region">Where in the world? <span class="hint">(optional)</span></label>
      <select id="region">${["", "India", "United States", "United Kingdom", "Singapore", "Australia", "Canada"].map((r) => `<option value="${r}" ${w.region === r ? "selected" : ""}>${r || "Anywhere"}</option>`).join("")}</select></div></div>
    <div id="ideas">${w.ideas ? ideasHtml(w.ideas) : ""}</div>
    <div class="actions"><button class="btn" id="suggest" type="button">${w.ideas ? "Suggest again" : "Suggest case ideas"}</button><span class="muted small" id="suggestHint"></span></div>
  </div>`;
}

function bindIdeasBox() {
  const w = state.wizard;
  $("#topic").oninput = () => (w.topic = $("#topic").value);
  $("#region").onchange = () => (w.region = $("#region").value);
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
  if (w.topic.length < 3) return toast("Please type a topic of at least a few letters.", true);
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

function drawSourceStep() {
  const w = state.wizard;
  w.step = 1;
  app.innerHTML = `${hero("Create a new case")}${steps(1)}
    <div class="card">
      <h2>Step 1. What should the case be based on?</h2>
      <p class="muted">Pick one. You can use a news article, a document, your voice, or typed notes.</p>
      <div class="tiles">
        ${[["url", "Web link", "News or magazine article"], ["file", "Upload a file", "PDF, Word, text or audio"], ["voice", "Speak", "Describe the situation aloud"], ["text", "Type or paste", "Notes or article text"]]
          .map(([k, t, d]) => `<button class="tile ${w.kind === k ? "on" : ""}" data-k="${k}" aria-pressed="${w.kind === k}"><strong>${t}</strong><span class="small">${d}</span></button>`).join("")}
      </div>
      <div id="srcInput"></div>
      ${aiNotice()}
      <div class="actions"><button class="btn big" id="next">Continue →</button>${w.url || w.text || w.file ? `<button class="btn ghost" id="over">Start over</button>` : ""}<span class="muted small" id="nextHint"></span></div>
    </div>${ideasBox()}`;
  bindIdeasBox();
  $$(".tile").forEach((b) => (b.onclick = () => { w.kind = b.dataset.k; drawSourceStep(); }));
  const box = $("#srcInput");
  if (w.kind === "url") {
    box.innerHTML = `<div class="field"><label for="url">Paste the article's web address</label><input id="url" type="url" placeholder="https://www.example.com/news/company-faces-…" value="${esc(w.url || "")}"></div>
      <div class="tip">Example: a business newspaper story about a company facing a tough decision. If the site has a paywall, download it as PDF and use <b>Upload a file</b>.</div>`;
  } else if (w.kind === "file") {
    box.innerHTML = `<input id="file" type="file" class="sr-only" accept=".pdf,.docx,.txt,.md,.mp3,.m4a,.wav,.ogg,.webm,.mp4,.aac"><label class="drop" id="drop" for="file"><b>Click to choose a file</b> or drag it here<div class="small muted">PDF, Word (.docx), text (.txt) or audio (.mp3, .m4a, .wav) up to 25 MB</div><div id="fname" style="margin-top:8px;font-weight:600"></div></label>`;
    const drop = $("#drop"), fi = $("#file");
    const pick = (f) => { w.file = f; $("#fname").textContent = f ? "Selected: " + f.name : ""; };
    fi.onchange = () => pick(fi.files[0]);
    drop.ondragover = (e) => { e.preventDefault(); drop.classList.add("over"); };
    drop.ondragleave = () => drop.classList.remove("over");
    drop.ondrop = (e) => { e.preventDefault(); drop.classList.remove("over"); pick(e.dataTransfer.files[0]); };
    if (w.file) pick(w.file);
  } else if (w.kind === "voice") {
    const SR = window.SpeechRecognition || window.webkitSpeechRecognition;
    box.innerHTML = `<div style="text-align:center;margin:10px 0 20px">
        ${SR ? `<button class="btn" id="mic" aria-pressed="false">Start speaking</button><p id="micHint" class="muted" style="margin-top:10px">Describe the business situation, then press the button again to stop.</p>` : `<p class="muted">Live dictation works in Chrome and Edge. In this browser, record a voice memo on your phone and use <b>Upload a file</b>, or type below.</p>`}
      </div>
      <div class="field"><label for="txt">What you said <span class="hint">(you can correct it here)</span></label><textarea id="txt" rows="8" placeholder="For example: A major Indian retail company is struggling with declining customer loyalty despite expanding its digital presence…">${esc(w.text || "")}</textarea></div>
      ${SR ? `<p class="small muted">Live dictation uses your browser's speech service, which may send the audio to the browser maker.</p>` : ""}
      <div class="tip">Tip: mention the company or industry, what happened, the numbers you know, and the decision the manager faces.</div>`;
    if (SR) setupDictation(SR);
  } else {
    box.innerHTML = `<div class="field"><label for="txt">Paste the article text or type your notes</label><textarea id="txt" rows="12" placeholder="Paste text here…">${esc(w.text || "")}</textarea></div>`;
  }
  for (const [id, key] of [["#url", "url"], ["#txt", "text"]]) { const el = $(id); if (el) el.oninput = () => (w[key] = el.value); }
  if ($("#over")) $("#over").onclick = startOver;
  $("#next").onclick = readSource;
}

function setupDictation(SR) {
  const rec = new SR(); rec.continuous = true; rec.interimResults = true; rec.lang = navigator.language || "en-IN";
  let on = false, base = "";
  const mic = $("#mic"), txt = $("#txt");
  rec.onresult = (e) => {
    let fin = "", interim = "";
    for (let i = e.resultIndex; i < e.results.length; i++) { const t = e.results[i][0].transcript; if (e.results[i].isFinal) fin += t + " "; else interim += t; }
    base += fin; txt.value = (base + interim).trim(); state.wizard.text = txt.value;
  };
  rec.onend = () => { if (on && mic.isConnected) rec.start(); }; // leaving the page stops the microphone
  rec.onerror = (e) => { if (e.error === "not-allowed") { toast("Please allow microphone access in your browser.", true); on = false; mic.classList.remove("rec"); mic.textContent = "Start speaking"; mic.setAttribute("aria-pressed", "false"); } };
  mic.onclick = () => {
    on = !on; mic.classList.toggle("rec", on);
    mic.textContent = on ? "Stop" : "Start speaking"; mic.setAttribute("aria-pressed", String(on));
    $("#micHint").textContent = on ? "Listening… speak naturally. Press again when you're done." : "Stopped. Check the text below, then press Continue.";
    if (on) { base = txt.value ? txt.value + " " : ""; rec.start(); } else rec.stop();
  };
}

async function readSource() {
  const w = state.wizard, b = $("#next");
  const fd = new FormData(); fd.append("kind", w.kind);
  if (w.kind === "url") { w.url = $("#url").value.trim(); if (!w.url) return toast("Please paste a web address.", true); fd.append("url", w.url); }
  else if (w.kind === "file") { if (!w.file) return toast("Please choose a file.", true); fd.append("file", w.file); }
  else { w.text = $("#txt").value.trim(); if (w.text.length < 200) return toast("Please add a little more detail: at least a few sentences.", true); fd.append("text", w.text); }
  busy(b, true, "Reading your source…"); $("#nextHint").textContent = "This usually takes 20 to 60 seconds.";
  const nav = state.nav;
  try {
    w.source = await api("/api/sources/read", { method: "POST", body: fd });
    w.step = 2; w.fields = {};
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
    <div class="card" id="context">
      <h2>Step 2. Check the teaching context</h2>
      <div class="ai-suggest"><b>We read your source (${s.chars.toLocaleString()} characters).</b> ${esc(a.summary || "")}
        ${a.case_worthiness != null ? `<div class="small" style="margin-top:6px">Case potential: <b>${esc(a.case_worthiness)}/100</b>. ${esc(a.case_worthiness_reason || "")}</div>` : ""}</div>
      <p class="muted">We've filled these in from the source. Change anything that doesn't fit your course.</p>
      <div class="field"><label for="c_title">Working title <span class="hint">(the AI will suggest a better one)</span></label><input type="text" id="c_title" value="${esc(s.title || a.headline || "")}"></div>
      <div class="row">${selectField("industry", "Industry", "", sc.industry)}${selectField("function", "Business function", "", sc.function)}</div>
      <div class="row">${selectField("role", "Protagonist's role", "(who makes the decision)", sc.role)}${selectField("maturity", "Organisation maturity", "", sc.maturity)}</div>
      <div class="row">${selectField("geography", "Geography", "", sc.geography)}
        <div class="field"><label for="c_audience">Students</label><select id="c_audience"><option>MBA / PGDM</option><option>Undergraduate</option><option>Executive education</option><option>PhD / Doctoral</option></select></div></div>
      <div class="row">
        <div class="field"><label for="c_length">Case length</label><select id="c_length"><option value="short">Short (about 1,500 words, 45-min class)</option><option value="standard" selected>Standard (about 3,000 words)</option><option value="long">Long (about 5,000 words)</option></select></div>
        <div class="field"><label for="c_disguise">Company names</label><select id="c_disguise"><option value="no">Use real names from the source</option><option value="yes">Disguise the company (change names)</option></select></div></div>
      <div class="row">
        <div class="field"><label for="c_course">Course <span class="hint">(optional)</span></label><input type="text" id="c_course" placeholder="e.g. Marketing Management, Term 2"></div>
        <div class="field"><label for="c_language">Language</label><input type="text" id="c_language" value="English" list="l_lang"><datalist id="l_lang"><option value="English"><option value="Hindi"><option value="Spanish"><option value="French"><option value="German"><option value="Arabic"></datalist></div></div>
      <div class="field"><label for="c_focus">Anything else the case should emphasise? <span class="hint">(optional)</span></label>
        <textarea id="c_focus" rows="3" placeholder="e.g. Make students calculate customer lifetime value. Focus on ethical trade-offs."></textarea></div>
      ${materialChoices()}
      <details><summary>See the text we read from your source</summary><div class="preview">${esc(s.text.slice(0, 6000))}${s.text.length > 6000 ? "\n…" : ""}</div></details>
      ${aiNotice()}
      <div class="actions"><button class="btn ghost" id="back">← Back</button><button class="btn big" id="go">Write my case</button><button class="btn ghost" id="over">Start over</button></div>
    </div>`;
  w.step = 2;
  const typed = $$("#context [id^=c_], #context input[name=material]");
  const slot = (el) => (el.type === "checkbox" ? "m_" + el.value : el.id);
  w.fields ||= {};
  typed.forEach((el) => {
    const box = el.type === "checkbox", key = slot(el);
    if (key in w.fields) el[box ? "checked" : "value"] = w.fields[key];
    el.oninput = () => (w.fields[key] = box ? el.checked : el.value);
  });
  $("#over").onclick = startOver;
  $("#back").onclick = drawSourceStep;
  $("#go").onclick = async () => {
    const g = (k) => $("#c_" + k).value.trim();
    const ctx = { industry: g("industry"), function: g("function"), role: g("role"), maturity: g("maturity"), geography: g("geography"),
      audience: g("audience"), length: g("length"), disguise: g("disguise") === "yes" ? "Yes, disguise company and people names" : "", course: g("course"), language: g("language"), focus: g("focus") };
    const b = $("#go"); busy(b, true, "Starting…");
    try {
      const r = await api("/api/cases", { method: "POST", json: { source_kind: s.kind, source_ref: s.ref || "", source_text: s.text, title: g("title"), context: ctx, analysis: s.analysis || null, materials: chosenMaterials() } });
      state.wizard = null;
      location.hash = "#/case/" + r.id;
    } catch (e) { toast(e.message, true); busy(b, false); }
  };
}

/* ------------------------------------------------------------------ case view */
const STAGES = ["Reading and analysing your source", "Designing the decision dilemma", "Writing the case narrative", "Building stakeholder views and exhibits", "Writing the teaching note", "Running quality checks"];

async function viewCase(id, tab) {
  const nav = state.nav;
  await loadStatus();
  const c = await api("/api/cases/" + id);
  if (nav !== state.nav) return;
  stopPoll();
  if (c.status === "queued" || c.status === "running") return drawProgress(c);
  if (c.status === "failed") return drawFailed(c);
  drawCase(c, TABS.some(([k]) => k === tab) ? tab : "case");
}

function drawProgress(c) {
  const idx = STAGES.indexOf(c.stage);
  app.innerHTML = `${hero("Writing your case")}${steps(3)}
    <div class="card"><h2>${esc(c.title)}</h2>
      <p class="muted">This takes about 3 to 8 minutes, longer if an AI service is busy. You can close this page; we'll put a message in your Inbox${state.status.email ? " and email you" : ""} when it's ready.</p>
      ${c.notice ? `<div class="case-notice" role="status">${esc(localTimes(c.notice))}</div>` : ""}
      <div class="progress"><div style="width:${Number(c.progress) || 0}%"></div></div>
      <p style="margin-top:10px"><span class="spinner dark"></span> <b>${esc(c.stage || "Starting")}</b> · ${Number(c.progress) || 0}%</p>
      <ul class="stage-list">${STAGES.map((s, i) => `<li class="${idx > i || c.progress === 100 ? "done" : idx === i ? "now" : ""}">${idx > i ? "✓" : idx === i ? "➜" : "○"} ${s}</li>`).join("")}</ul>
      ${(c.materials || []).length ? `<p class="muted">After the case: ${c.materials.map(materialLabel).join(", ")}.</p>` : ""}
    </div>`;
  pollProgress(c, state.nav);
}

function pollProgress(c, nav) {
  schedulePoll(async () => {
    const n = await api("/api/cases/" + c.id).catch(() => null);
    if (nav !== state.nav) return;
    if (!n) return pollProgress(c, nav);
    if (n.status === "ready" || n.status === "failed") {
      if (n.status === "ready") { drawCase(n); toast("Your case is ready!"); } else drawFailed(n);
    } else if (n.stage !== c.stage || n.progress !== c.progress || n.notice !== c.notice) drawProgress(n);
    else pollProgress(c, nav);
  }, 3000);
}

function drawFailed(c) {
  app.innerHTML = `${hero("We couldn't finish this case")}<div class="card"><p><b>${esc(c.error || "Unknown problem.")}</b></p>
    ${c.notice ? `<div class="case-notice">${esc(localTimes(c.notice))}</div>` : ""}
    <p class="muted">Your source is saved. You can try again, or start a new case with a different source.</p>
    ${aiNotice()}
    <div class="actions"><button class="btn" id="retry">Try again</button><a class="btn ghost" href="#/new">Use a different source</a><button class="btn ghost" id="del">Delete</button></div></div>`;
  $("#retry").onclick = async () => {
    const b = $("#retry"); busy(b, true, "Starting…");
    try { await api(`/api/cases/${c.id}/retry`, { method: "POST" }); await viewCase(c.id); }
    catch (e) { toast(e.message, true); busy(b, false); }
  };
  $("#del").onclick = () => deleteCase(c);
}

const TABS = [["case", "Case"], ["exhibits", "Exhibits"], ["stakeholders", "Stakeholders"], ["tn", "Teaching note"], ["materials", "Learning materials"], ["quality", "Quality check"], ["source", "Source"]];

// On a phone the row of tabs scrolls sideways: keep the current one in sight.
function showTab(el) { if (el?.parentElement) el.parentElement.scrollLeft = el.offsetLeft - el.parentElement.offsetLeft - 24; }

function drawCase(c, tab = "case") {
  const p = c.package;
  state.case = c; state.pkg = p; state.editing = false;
  stopPoll(); // the materials tab starts its own
  app.innerHTML = `
    <header class="page-hero no-print">
      <a href="#/cases" class="crumb">← My cases</a><h1>${esc(c.title)}</h1>
        <div class="chips">${Object.entries(c.context).filter(([k, v]) => v && ["industry", "function", "role", "maturity", "geography", "audience"].includes(k)).map(([, v]) => `<span class="chip">${esc(v)}</span>`).join("")}
        ${p.demo ? `<span class="chip sample">Sample (demo mode)</span>` : ""}</div>
      <div class="toolbar">
        <button class="btn ghost small" id="edit">Edit</button>
        <button class="btn ghost small" id="share">Share with students</button>
        <button class="btn ghost small" id="dl">Download</button>
        <button class="btn ghost small" id="more">History</button>
        <a class="btn ghost small" href="#/case/${c.id}/arena">🏆 Case Arena game</a>
      </div>
    </header>
    <div id="editbar" class="card editbar no-print" hidden>
      <b>Editing.</b> Click any highlighted text to change it. <div class="actions" style="margin-top:8px"><button class="btn ok small" id="save">Save changes</button><button class="btn ghost small" id="cancel">Cancel</button></div></div>
    ${(p.notices || []).length ? `<div class="case-notice no-print"><b>Please note:</b><ul>${p.notices.map((n) => `<li>${esc(n)}</li>`).join("")}</ul></div>` : ""}
    <p class="small muted no-print">This is an AI-written draft. Check facts, figures and quotes before you teach or share it.</p>
    <div class="tabs">${TABS.map(([k, l]) => `<button data-t="${k}" class="${k === tab ? "on" : ""}" aria-pressed="${k === tab}">${l}</button>`).join("")}</div>
    <div id="pane"></div>`;
  $$(".tabs button").forEach((b) => (b.onclick = () => {
    if (!discardEdits()) return;
    history.replaceState(null, "", `#/case/${c.id}/${b.dataset.t}`); // a refresh stays on this tab
    state.hash = location.hash;
    drawCase(state.case, b.dataset.t);
  }));
  showTab($(".tabs button.on"));
  $("#edit").onclick = () => setEditing(true);
  $("#cancel").onclick = () => drawCase(state.case, tab);
  $("#save").onclick = saveEdits;
  $("#share").onclick = shareDialog;
  $("#dl").onclick = downloadDialog;
  $("#more").onclick = moreDialog;
  drawPane(tab);
}

function setEditing(on) {
  if (on && !state.editing) state.before = editedText();
  state.editing = on;
  $("#editbar").hidden = !on; $("#pane").classList.toggle("editing", on);
  $$("#pane [data-path]").forEach((el) => (el.contentEditable = on ? "plaintext-only" : "false"));
  if (on && !$("#pane [data-path]")) toast("This tab can't be edited directly. Use the Case, Exhibits, Stakeholders or Teaching note tabs.");
}

function ed(path, text, tag = "div", cls = "") {
  return `<${tag} class="ed ${cls}" data-path="${path}">${esc(text)}</${tag}>`;
}
function edLines(path, arr, ordered = false) {
  const t = ordered ? "ol" : "ul";
  return `<${t}>${(arr || []).map((x, i) => `<li>${ed(`${path}.${i}`, x, "span")}</li>`).join("")}</${t}>`;
}
function aiBox(part, placeholder) {
  return `<div class="ai-box no-print"><input type="text" id="aiInstr" placeholder="${esc(placeholder)}"><button class="btn small" id="aiGo" data-part="${part}">Revise with AI</button></div>${aiNotice()}`;
}

// A case drafted from a news item that could not be read stores {"title","url"} as its reference.
function sourceLine(kind, ref) {
  let url = ref, label = ref;
  if (kind === "event") {
    try { const e = JSON.parse(ref); url = e.url; label = e.title || e.url; } catch {}
  }
  const link = safeUrl(url) ? `<a href="${esc(url)}" target="_blank" rel="noopener noreferrer">${esc(label)}</a>` : esc(label);
  return `Type: ${esc(kind === "event" ? "news event" : kind)}${link ? " · " + link : ""}`;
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
    pane.innerHTML = aiBox("exhibits", "e.g. Add a 5-year income statement, or convert figures to US dollars") + `<div class="doc">${(ex.exhibits || []).map((e, i) => `
      <h2>Exhibit ${i + 1}: ${ed(`exhibits.exhibits.${i}.title`, e.title, "span")}</h2>
      <div class="table-wrap"><table class="ex"><thead><tr>${(e.columns || []).map((h, j) => `<th>${ed(`exhibits.exhibits.${i}.columns.${j}`, h, "span")}</th>`).join("")}</tr></thead>
      <tbody>${(e.rows || []).map((r, ri) => `<tr>${(e.columns || []).map((_, j) => `<td>${ed(`exhibits.exhibits.${i}.rows.${ri}.${j}`, r[j] ?? "", "span")}</td>`).join("")}</tr>`).join("")}</tbody></table></div>
      ${e.note ? `<div class="ex-note">Note: ${ed(`exhibits.exhibits.${i}.note`, e.note, "span")}</div>` : ""}
      <div class="ex-note">Source: ${ed(`exhibits.exhibits.${i}.source`, e.source, "span")}</div>`).join("") || "<p>No exhibits.</p>"}</div>`;
  } else if (tab === "stakeholders") {
    pane.innerHTML = aiBox("exhibits", "e.g. Add the perspective of a regulator, or of employees") + `<div class="doc"><h2 class="doc-title">Stakeholder perspectives</h2>${(ex.stakeholders || []).map((s, i) => `
      <div class="stake">${ed(`exhibits.stakeholders.${i}.name`, s.name, "h3")}<div class="muted">${ed(`exhibits.stakeholders.${i}.role`, s.role, "span")} · Influence: ${ed(`exhibits.stakeholders.${i}.influence`, s.influence, "span")}</div>
      <p><b>Interests:</b> ${ed(`exhibits.stakeholders.${i}.interests`, s.interests, "span")}</p>
      <p><b>Likely position:</b> ${ed(`exhibits.stakeholders.${i}.position`, s.position, "span")}</p>
      ${ed(`exhibits.stakeholders.${i}.quote`, s.quote, "p", "quote")}</div>`).join("")}</div>`;
  } else if (tab === "tn") {
    const total = (tn.session_plan || []).reduce((a, s) => a + (Number(s.minutes) || 0), 0);
    pane.innerHTML = aiBox("teaching_note", "e.g. Make it a 60-minute session, or add a role-play exercise") + `<div class="doc">
      <div class="tn-banner">Teaching note: for instructors only. Students don't see this unless you choose to share it.</div>
      <h2 class="doc-title">Teaching note</h2>
      <h2>Synopsis</h2>${ed("teaching_note.synopsis", tn.synopsis)}
      <h2>Audience and positioning</h2>${ed("teaching_note.audience", tn.audience)}
      <h2>Learning objectives</h2>${edLines("teaching_note.learning_objectives", tn.learning_objectives)}
      <h2>Assignment questions</h2>${edLines("teaching_note.assignment_questions", tn.assignment_questions, true)}
      <h2>Suggested pre-reading</h2>${edLines("teaching_note.pre_reading", tn.pre_reading)}
      <h2>Session plan (${total} minutes)</h2>${(tn.session_plan || []).map((s, i) => `<h3>${ed(`teaching_note.session_plan.${i}.segment`, s.segment, "span")} · ${esc(s.minutes)} min</h3>
        ${edLines(`teaching_note.session_plan.${i}.questions`, s.questions)}${ed(`teaching_note.session_plan.${i}.instructor_notes`, s.instructor_notes, "p", "muted")}`).join("")}
      <h2>Analysis and model answers</h2>${(tn.analysis || []).map((a, i) => `<h3>${ed(`teaching_note.analysis.${i}.question`, a.question, "span")}</h3>${ed(`teaching_note.analysis.${i}.model_answer`, a.model_answer)}`).join("")}
      <h2>Quantitative walkthrough</h2>${ed("teaching_note.quantitative_walkthrough", tn.quantitative_walkthrough)}
      <h2>Board plan</h2>${ed("teaching_note.board_plan", tn.board_plan)}
      <h2>Epilogue</h2>${ed("teaching_note.epilogue", tn.epilogue)}
      <h2>Assessment rubric</h2><div class="table-wrap"><table class="ex"><thead><tr><th>Criterion</th><th>Excellent</th><th>Adequate</th><th>Weak</th></tr></thead><tbody>
      ${(tn.rubric || []).map((r, i) => `<tr>${["criterion", "excellent", "adequate", "weak"].map((k) => `<td>${ed(`teaching_note.rubric.${i}.${k}`, r[k], "span")}</td>`).join("")}</tr>`).join("")}</tbody></table></div></div>`;
  } else if (tab === "materials") {
    pane.innerHTML = `<p class="muted"><span class="spinner dark"></span> Loading…</p>`;
    drawMaterials(state.case, pane).catch((e) => { pane.innerHTML = `<div class="card"><p>${esc(e.message)}</p></div>`; });
  } else if (tab === "quality") {
    const q = p.quality || {};
    pane.innerHTML = `<div class="card"><div class="row" style="align-items:center"><div style="flex:0 0 auto"><div class="score-ring">${esc(q.overall_score ?? "–")}<span class="muted" style="font-size:1rem">/100</span></div></div>
      <div><h2 style="margin:0">Quality check</h2><p class="muted" style="margin:0">An automatic editorial review. Please read the case yourself before teaching it.</p></div></div>
      ${(q.checks || []).map((c) => `<div class="check"><span class="mark ${c.passed ? "y" : "n"}">${c.passed ? "✓" : "!"}</span><div><b>${esc(c.name)}</b><div class="muted small">${esc(c.note)}</div></div></div>`).join("")}
      <h3 style="margin-top:20px">Faithfulness to the source</h3><p>${esc(q.source_fidelity)}</p>
      <h3>Illustrative (invented) details to be aware of</h3><ul>${(q.illustrative_elements || []).map((x) => `<li>${esc(x)}</li>`).join("") || "<li>None reported.</li>"}</ul>
      <h3>Suggestions</h3><ul>${(q.suggestions || []).map((x) => `<li>${esc(x)}</li>`).join("")}</ul>
      ${p.models ? `<p class="small muted">Written with: ${esc([...new Set(Object.values(p.models).map((m) => `${m.provider} (${m.model})`))].join(", "))}</p>` : ""}</div>`;
  } else if (tab === "source") {
    const a = p.analysis || {};
    pane.innerHTML = `<div class="card"><h2>Source</h2><p class="muted" style="overflow-wrap:anywhere">${sourceLine(state.case.source_kind, state.case.source_ref)}</p>
      <h3>Key facts we found</h3><ul>${(a.key_facts || []).map((x) => `<li>${esc(x)}</li>`).join("")}</ul>
      <h3>Figures</h3><ul>${(a.figures || []).map((f) => `<li><b>${esc(f.label)}:</b> ${esc(f.value)} <span class="muted small">"${esc(f.source_quote)}"</span></li>`).join("")}</ul>
      <details><summary>Full source text</summary><div class="preview" style="max-height:500px">${esc(state.case.source_text)}</div></details></div>`;
  }
  const go = $("#aiGo");
  if (go) {
    const run = async () => {
      const instr = $("#aiInstr").value.trim();
      if (!instr) return toast("Type what you'd like to change first.", true);
      if (!discardEdits("The AI revision will replace your unsaved edits. Continue without saving them?")) return;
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

function setPath(obj, path, value) {
  const keys = path.split("."); let o = obj;
  for (let i = 0; i < keys.length - 1; i++) { const k = /^\d+$/.test(keys[i]) ? +keys[i] : keys[i]; if (o[k] == null) o[k] = /^\d+$/.test(keys[i + 1]) ? [] : {}; o = o[k]; }
  const last = keys[keys.length - 1]; o[/^\d+$/.test(last) ? +last : last] = value;
}

async function saveEdits() {
  const pkg = structuredClone(state.pkg);
  editedFields().forEach(([path, text]) => setPath(pkg, path, text.replace(/\n{3,}/g, "\n\n").trim()));
  const b = $("#save"); busy(b, true, "Saving…");
  const nav = state.nav;
  try {
    await api("/api/cases/" + state.case.id, { method: "PUT", json: { package: pkg } });
    toast("Saved."); const c = await api("/api/cases/" + state.case.id);
    if (nav === state.nav) drawCase(c, $(".tabs button.on").dataset.t);
  } catch (e) { toast(e.message, true); busy(b, false); }
}

const localUrl = (u) => (u ? u.replace(/^https?:\/\/[^/]+/, location.origin) : u);
function shareDialog() {
  const c = state.case; c.share_url = localUrl(c.share_url);
  const card = modal(`<h2>Share with students</h2>
    <p class="muted">Students open the link in any browser. No account needed. Anyone who has the link can see the case and exhibits, and the teaching note only if you tick it. Study cards and the infographic are included only if you tick them. Role-play briefs, quiz answers and the source are never shared. Review the case first.</p>
    <p class="muted small">Turning the link off and on again creates a new link: links you have already handed out stop working.</p>
    <label style="display:flex;gap:10px;align-items:center;font-weight:500"><input type="checkbox" id="shOn" ${c.share_url ? "checked" : ""}> Turn on the student link</label>
    <label style="display:flex;gap:10px;align-items:center;font-weight:500;margin-top:10px"><input type="checkbox" id="shTn" ${c.share_teaching_note ? "checked" : ""}> Also include the teaching note <span class="hint">(only for co-instructors)</span></label>
    <label style="display:flex;gap:10px;align-items:center;font-weight:500;margin-top:10px"><input type="checkbox" id="shCards" ${c.share_cards ? "checked" : ""}> Also include the study cards <span class="hint">(if you have made them)</span></label>
    <label style="display:flex;gap:10px;align-items:center;font-weight:500;margin-top:10px"><input type="checkbox" id="shIg" ${c.share_infographic ? "checked" : ""}> Also include the infographic <span class="hint">(if you have made it)</span></label>
    <div id="shLink" style="margin-top:16px"></div>
    <div class="actions"><button class="btn" id="shSave">Save</button><button class="btn ghost" data-close>Close</button></div>`);
  const show = (url) => ($("#shLink").innerHTML = url ? `<div class="row"><input type="text" readonly value="${esc(url)}" id="shUrl"><button class="btn small" id="copy" style="flex:0 0 auto">Copy link</button></div><p class="small" style="margin:8px 0 0"><a href="${esc(url)}" target="_blank" rel="noopener">Preview what students see ↗</a></p>` : `<p class="muted">The link is off.</p>`) && url && ($("#copy").onclick = () => { navigator.clipboard.writeText(url); toast("Link copied. Paste it into your LMS or email."); });
  show(c.share_url);
  $("#shSave").onclick = async () => {
    const r = await api(`/api/cases/${c.id}/share`, { method: "POST", json: { enabled: $("#shOn").checked, include_teaching_note: $("#shTn").checked, include_cards: $("#shCards").checked, include_infographic: $("#shIg").checked } });
    c.share_url = localUrl(r.share_url); c.share_teaching_note = $("#shTn").checked; c.share_cards = $("#shCards").checked; c.share_infographic = $("#shIg").checked; show(c.share_url); toast(r.share_url ? "Student link is on." : "Student link turned off.");
  };
}

function downloadDialog() {
  const id = state.case.id;
  const keep = state.editing ? " download" : ""; // without it the browser warns about leaving the page
  modal(`<h2>Download</h2><p class="muted">Word files open in Microsoft Word, Google Docs and LibreOffice, so you can format them your way.</p>
    <div class="actions" style="flex-direction:column;align-items:stretch">
      <a class="btn" href="/api/cases/${id}/export?part=case"${keep}>Student case + exhibits (Word)</a>
      <a class="btn ghost" href="/api/cases/${id}/export?part=tn"${keep}>Teaching note only (Word)</a>
      <a class="btn ghost" href="/api/cases/${id}/export?part=all"${keep}>Full package (Word)</a>
      <button class="btn ghost" id="pdf">Print or save as PDF (current tab)</button>
    </div><div class="actions"><button class="btn ghost" data-close>Close</button></div>`);
  $("#pdf").onclick = () => { closeModal(); setTimeout(() => window.print(), 200); };
}

async function moreDialog() {
  const c = state.case;
  const vs = await api(`/api/cases/${c.id}/versions`);
  modal(`<h2>History and more</h2><p class="muted">The first draft and the 19 newest versions are kept (fewer if your storage fills up). Restore any of them.</p>
    <div style="max-height:300px;overflow:auto">${vs.map((v, i) => `<div class="case-item"><div><b>${esc(v.note)}</b><div class="small muted">${when(v.created_at)}</div></div>${i ? `<button class="btn ghost small" data-v="${v.id}">Restore</button>` : `<span class="pill ready">Current</span>`}</div>`).join("")}</div>
    <div class="actions"><button class="btn danger small" id="delCase">Delete this case</button><button class="btn ghost" data-close>Close</button></div>`);
  $$("[data-v]").forEach((b) => (b.onclick = async () => { if (!discardEdits("Restoring replaces your unsaved edits. Continue without saving them?")) return; await api(`/api/cases/${c.id}/versions/${b.dataset.v}/restore`, { method: "POST" }); closeModal(); toast("Version restored."); viewCase(c.id); }));
  $("#delCase").onclick = () => deleteCase(c);
}

async function deleteCase(c) {
  if (!confirm(`Delete "${c.title}"? This can't be undone.`)) return;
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
  $("#topbar").hidden = true; $("#demoBanner").hidden = true;
  if (state.student?.token !== token || !$(".student")) {
    const nav = state.nav;
    const s = await api("/api/shared/" + encodeURIComponent(token));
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

  const pages = [
    ["start", "Overview", ""],
    ["case", "Case", `Read the story. About ${Math.max(1, Math.round(words / 200))} min.`,
      `${sections.length > 1 ? `<nav class="chips jump no-print" aria-label="On this page">${sections.map((x, i) => `<button class="chip" data-jump="${i}">${esc(x.heading)}</button>`).join("")}<button class="chip" data-jump="end">The Decision</button></nav>` : ""}
       ${para(n.opening)}${sections.map((x, i) => `<h2 id="sec-${i}">${esc(x.heading)}</h2>${para(x.body)}`).join("")}<h2 id="sec-end">The Decision</h2>${para(n.closing)}`],
    exhibits.length && ["exhibits", "Exhibits", "The numbers. Select a column heading to sort.",
      exhibits.map((e, i) => `<h2>Exhibit ${i + 1}: ${esc(e.title)}</h2><div class="table-wrap"><table class="ex"><thead><tr>${(e.columns || []).map((h) => `<th><button class="sort" data-sort>${esc(h)}</button></th>`).join("")}</tr></thead><tbody>${(e.rows || []).map((r) => `<tr>${(e.columns || []).map((_, j) => `<td>${esc(r[j] ?? "")}</td>`).join("")}</tr>`).join("")}</tbody></table></div>${e.note ? `<div class="ex-note">Note: ${esc(e.note)}</div>` : ""}<div class="ex-note">Source: ${esc(e.source)}</div>`).join("")],
    people.length && ["people", "Stakeholders", "Who is affected. Open each one to hear their side.",
      `<h2>Exhibit ${exhibits.length + 1}: Stakeholder perspectives</h2>${people.map((x) => `<details class="stake-card"><summary>${esc(x.name)} <span class="muted small">${esc(x.role)}</span></summary><p>${esc(x.interests)}</p><p class="quote">${esc(x.quote)}</p></details>`).join("")}`],
    s.infographic && ["infographic", "Infographic", "The case at a glance.",
      `<h2>Infographic</h2><div id="sharedInfographic">${(s.infographic.panels || []).map((p) => `<h3>${esc(p.title)}</h3><ul>${(p.items || []).map((x) => `<li><b>${esc(x.label)}</b> ${esc([x.value, x.detail].filter(Boolean).join(": "))}</li>`).join("")}</ul>`).join("")}</div>`],
    s.cards && ["cards", "Study cards", "Test yourself and mark what you know.", `<h2>Study cards</h2><div id="sharedCards"></div>`],
    ["decide", "Your decision", "Take a position before class.",
      `<div class="no-print"><h2>Your decision</h2><p class="muted">Saved only in this browser, never sent to your instructor. Copy it to bring it to class.</p>
       ${ANSWERS.map(([k, label]) => `<div class="field"><label for="a_${k}">${label}</label><textarea id="a_${k}" data-answer="${k}" rows="4">${esc(saved.answers[k] || "")}</textarea></div>`).join("")}
       <div class="actions"><button class="btn small" id="copyAnswer">Copy my answer</button></div></div>`],
    tn && ["note", "Teaching note", "For instructors.", sharedTeachingNote(tn)],
  ].filter(Boolean);
  pages[0][3] = `<h2 class="no-print">How to work through this case</h2><ol class="s-cards no-print">${pages.slice(1).map(([k, title, about]) => `<li><a href="#/s/${esc(token)}/${k}" data-p="${k}"><b>${title}</b><span class="muted small">${about}</span></a></li>`).join("")}</ol>`;

  state.student = { token, saved, save, pages, infographic: s.infographic };
  app.innerHTML = `<div class="panel-wrap landing student"><header class="page-hero">
    <div class="brand shared-brand no-print"><span class="logo">C</span> Casewright</div>
    <h1>${esc(s.blueprint?.title || s.title)}</h1>${s.blueprint?.subtitle ? `<p>${esc(s.blueprint.subtitle)}</p>` : ""}</header>
    <nav class="tabs s-nav no-print" aria-label="Case pages">${pages.map(([k, title]) => `<a href="#/s/${esc(token)}/${k}" data-p="${k}">${title}</a>`).join("")}</nav>
    <div class="doc">
      <div class="progress no-print" aria-hidden="true"><div class="s-bar"></div></div>
      <p class="small muted no-print s-count" role="status"></p>
      <div class="disclaimer">Prepared by ${esc(s.author)}${s.institution ? ", " + esc(s.institution) : ""}. This case was developed solely as the basis for class discussion.</div>
      ${pages.map(([k, , , body]) => `<section class="s-page" data-p="${k}">${body}</section>`).join("")}
      <nav class="pager no-print" aria-label="Previous and next page"></nav>
    </div>
    <p class="no-print muted small" style="text-align:center;margin-top:16px"><button class="linkbtn" id="printShared">Print or save the whole case as PDF</button> · Made with Casewright</p></div>`;

  if (s.cards) cardViewer($("#sharedCards"), s.cards, { known: saved.known, save });
  $$("[data-answer]").forEach((t) => (t.oninput = () => { saved.answers[t.dataset.answer] = t.value; save(); }));
  $$("[data-sort]").forEach((b) => (b.onclick = () => sortTable(b.closest("th"))));
  $$("[data-jump]").forEach((b) => (b.onclick = () => $("#sec-" + b.dataset.jump).scrollIntoView({ behavior: "smooth" })));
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
  $(".s-bar").style.width = Math.round((seen / pages.length) * 100) + "%";
  $(".s-count").textContent = `Page ${i + 1} of ${pages.length} · ${seen} visited`;
  const link = (p, cls, text) => (p ? `<a class="btn ${cls}" href="#/s/${esc(token)}/${p[0]}">${text(p[1])}</a>` : "<span></span>");
  $(".pager").innerHTML = link(pages[i - 1], "ghost", (t) => "← " + t) + link(pages[i + 1], "", (t) => t + " →");
  // Drawn when first opened: the drawing library cannot measure text on a hidden page.
  if (key === "infographic" && !state.student.drawn) {
    state.student.drawn = true;
    infographic($("#sharedInfographic"), drawing).catch((e) => toast(e.message, true));
  }
}

// Ascending, descending, then the order the author chose.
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
    ${section("Assessment rubric", (tn.rubric || []).length ? `<div class="table-wrap"><table class="ex"><thead><tr><th>Criterion</th><th>Excellent</th><th>Adequate</th><th>Weak</th></tr></thead><tbody>${tn.rubric.map((r) => `<tr>${["criterion", "excellent", "adequate", "weak"].map((k) => `<td>${esc(r[k])}</td>`).join("")}</tr>`).join("")}</tbody></table></div>` : "")}`;
}
const para = (t) => String(t || "").split(/\n\n+/).map((x) => `<p>${esc(x)}</p>`).join("");

/* ------------------------------------------------------------------ Method 2: monitor */
async function viewMonitor() {
  const nav = state.nav;
  await loadStatus();
  const [wls, events] = await Promise.all([api("/api/watchlists"), api("/api/events?status=new")]);
  if (nav !== state.nav) return;
  const next = state.status.next_scan ? when(state.status.next_scan) : null;
  app.innerHTML = `${hero("Case ideas", { sub: `Casewright scans the news every ${state.status.scan_hours} hours for events that would make strong cases${next ? ` (next scan: ${next})` : ""}.`, after: `<button class="btn" id="newW">+ New watchlist</button>` })}
    <div class="card"><h2>Your watchlists</h2>
      ${wls.length ? wls.map((w) => `<div class="case-item"><div><b>${esc(w.name)}</b> ${w.active ? "" : `<span class="pill">Paused</span>`}
        <div class="chips" style="margin-top:4px">${[...w.industries, ...w.keywords].map((x) => `<span class="chip">${esc(x)}</span>`).join("")}</div>
        <div class="small muted">Min. score ${w.min_score} · last checked ${w.last_scan ? when(w.last_scan) : "never"} · ${w.new_events} new</div></div>
        <div class="toolbar"><button class="btn small" data-scan="${w.id}">Check now</button><button class="btn ghost small" data-edit="${w.id}">Edit</button></div></div>`).join("")
        : `<div class="empty"><p>No watchlists yet. Create one to start receiving case ideas.</p></div>`}
    </div>
    <div class="card"><div class="case-head"><h2 id="evTitle">New case ideas (${events.length})</h2><a href="#" id="showDismissed" class="small">Show dismissed</a></div>${aiNotice()}<div id="events"></div></div>`;
  drawEvents(events);
  $("#newW").onclick = () => watchDialog();
  $$("[data-edit]").forEach((b) => (b.onclick = () => watchDialog(wls.find((w) => w.id === b.dataset.edit))));
  $$("[data-scan]").forEach((b) => (b.onclick = async () => {
    busy(b, true, "Checking news…");
    try { const r = await api(`/api/watchlists/${b.dataset.scan}/scan`, { method: "POST" }); toast(r.flagged ? `Found ${r.flagged} new idea(s)!` : "No new ideas right now. We'll keep checking."); viewMonitor(); }
    catch (e) { toast(e.message, true); busy(b, false); }
  }));
  let dismissed = false;
  $("#showDismissed").onclick = async (e) => {
    e.preventDefault();
    const link = e.target;
    dismissed = !dismissed;
    const list = await api("/api/events?status=" + (dismissed ? "dismissed" : "new"));
    drawEvents(list, dismissed);
    link.textContent = dismissed ? "Back to new ideas" : "Show dismissed";
    $("#evTitle").textContent = dismissed ? "Dismissed ideas" : `New case ideas (${list.length})`;
  };
}

function drawEvents(events, dismissed = false) {
  $("#events").innerHTML = events.length ? events.map((e) => `<div class="event">
      <div class="score ${e.score >= 75 ? "hi" : ""}" title="Case-worthiness score">${esc(e.score)}</div>
      <div><h3>${safeUrl(e.url) ? `<a href="${esc(e.url)}" target="_blank" rel="noopener noreferrer">${esc(e.title)}</a>` : esc(e.title)}</h3>
        <div class="small muted">${esc(e.source || "")} ${e.published ? "· " + esc(e.published) : ""} · ${esc(e.watchlist || "")}</div>
        <p style="margin:6px 0 0"><b>Possible dilemma:</b> ${esc(e.dilemma)}</p><p class="small muted" style="margin:0">${esc(e.rationale)}</p></div>
      <div class="acts"><button class="btn small" data-draft="${e.id}">Draft as case</button>${dismissed ? "" : `<button class="btn ghost small" data-dis="${e.id}">Not interested</button>`}</div></div>`).join("")
    : `<div class="empty">${dismissed ? "Nothing dismissed." : "No new ideas yet. Press <b>Check now</b> on a watchlist, or wait for the next automatic scan."}</div>`;
  $$("[data-dis]").forEach((b) => (b.onclick = async () => { await api(`/api/events/${b.dataset.dis}/dismiss`, { method: "POST" }); b.closest(".event").remove(); }));
  $$("[data-draft]").forEach((b) => (b.onclick = async () => {
    busy(b, true, "Starting…");
    try { const r = await api(`/api/events/${b.dataset.draft}/draft`, { method: "POST", json: { context: {} } }); location.hash = "#/case/" + r.id; }
    catch (e) { toast(e.message, true); busy(b, false); }
  }));
}

function watchDialog(w) {
  const v = w || { name: "", industries: [], keywords: [], regions: [], feeds: [], min_score: 60, active: true };
  modal(`<h2>${w ? "Edit" : "New"} watchlist</h2>
    <div class="field"><label for="wn">Name</label><input type="text" id="wn" value="${esc(v.name)}" placeholder="e.g. Indian retail and consumer brands"></div>
    <div class="field"><label for="wi">Industries <span class="hint">(separate with commas)</span></label><input type="text" id="wi" value="${esc(v.industries.join(", "))}" placeholder="Retail, FMCG, Fintech"></div>
    <div class="field"><label for="wk">Keywords or company names <span class="hint">(separate with commas)</span></label><input type="text" id="wk" value="${esc(v.keywords.join(", "))}" placeholder="customer loyalty, acquisition, Tata, layoffs"></div>
    <div class="field"><label for="wr">Countries or regions <span class="hint">(optional)</span></label><input type="text" id="wr" value="${esc(v.regions.join(", "))}" placeholder="India"></div>
    <div class="field"><label for="ws">Only alert me for ideas scoring at least: <b id="wsv">${v.min_score}</b></label><input type="range" id="ws" min="30" max="90" step="5" value="${v.min_score}" style="width:100%"></div>
    <details><summary>Advanced: extra news feeds (RSS)</summary><textarea id="wf" rows="3" placeholder="One RSS feed address per line">${esc(v.feeds.join("\n"))}</textarea></details>
    <label style="display:flex;gap:10px;align-items:center;font-weight:500;margin-top:12px"><input type="checkbox" id="wa" ${v.active ? "checked" : ""}> Active (scan automatically)</label>
    <div class="actions"><button class="btn" id="wsave">Save</button><button class="btn ghost" data-close>Cancel</button>${w ? `<button class="btn danger small" id="wdel" style="margin-left:auto">Delete</button>` : ""}</div>`);
  $("#ws").oninput = () => ($("#wsv").textContent = $("#ws").value);
  const list = (id) => $(id).value.split(/[,\n]/).map((x) => x.trim()).filter(Boolean);
  $("#wsave").onclick = async () => {
    const body = { name: $("#wn").value.trim() || "My watchlist", industries: list("#wi"), keywords: list("#wk"), regions: list("#wr"), feeds: list("#wf"), min_score: +$("#ws").value, active: $("#wa").checked };
    try {
      if (w) await api("/api/watchlists/" + w.id, { method: "PUT", json: body });
      else await api("/api/watchlists", { method: "POST", json: body });
      closeModal(); toast(w ? "Watchlist updated." : "Watchlist created. Press 'Check now' to see ideas immediately."); viewMonitor();
    } catch (e) { toast(e.message, true); }
  };
  if (w) $("#wdel").onclick = async () => { if (!confirm("Delete this watchlist?")) return; await api("/api/watchlists/" + w.id, { method: "DELETE" }); closeModal(); viewMonitor(); };
}

/* ------------------------------------------------------------------ inbox & settings */
async function viewInbox() {
  const ns = await api("/api/notifications");
  app.innerHTML = `${hero("Inbox", { after: ns.some((n) => !n.read) ? `<button class="btn ghost small" id="markAll">Mark all as read</button>` : "" })}
    <div class="card">${ns.length ? ns.map((n) => `<div class="case-item" style="align-items:flex-start"><div>
      <b>${n.read ? "" : "● "}${esc(n.subject)}</b><div class="small muted">${when(n.created_at)}${n.emailed ? " · also emailed" : ""}</div>
      <p class="small" style="white-space:pre-wrap;margin:6px 0 0">${esc(n.body.slice(0, 600))}</p></div>${String(n.link || "").startsWith("#/") || safeUrl(n.link) ? `<a class="btn ghost small" href="${esc(n.link)}">Open</a>` : ""}</div>`).join("")
      : `<div class="empty">No messages yet. You'll get a message here when a case is ready or new case ideas are found.</div>`}</div>`;
  if ($("#markAll")) $("#markAll").onclick = async () => { await api("/api/notifications/read", { method: "POST" }); updateUnread(); viewInbox(); };
  else if (ns.length) { await api("/api/notifications/read", { method: "POST" }); updateUnread(); }
}

function viewSettings() {
  const m = state.me, forced = !!m.must_change_password;
  const profile = `<div class="card narrow">
    <div class="field"><label for="sn">Name</label><input type="text" id="sn" maxlength="120" value="${esc(m.name)}"></div>
    <div class="field"><label for="si">Institution</label><input type="text" id="si" maxlength="200" value="${esc(m.institution)}"></div>
    <div class="field"><label>Email</label><input type="text" value="${esc(m.email)}" disabled></div>
    <label style="display:flex;gap:10px;align-items:center;font-weight:500"><input type="checkbox" id="se" ${m.email_alerts ? "checked" : ""}> Email me when cases are ready and when new case ideas are found</label>
    ${state.status.email ? "" : `<p class="small muted" style="margin-top:8px">Note: email isn't set up on this server yet, so messages go to your Inbox only.</p>`}
    <div class="actions"><button class="btn" id="ssave">Save</button></div></div>`;
  app.innerHTML = `${hero(forced ? "Choose a new password" : "Settings")}${forced ? "" : profile}
    <div class="card narrow"><h2>Change password</h2>
    ${forced ? `<p>You signed in with a temporary password. Choose your own password to continue.</p>` : `<p class="muted">Changing it signs you out on your other devices.</p>`}
    <form id="pwf"><div class="field"><label for="pc">${forced ? "Temporary password" : "Current password"}</label><input type="password" id="pc" maxlength="200" required autocomplete="current-password"></div>
    <div class="field"><label for="pn">New password <span class="hint">(at least 8 characters, not a common one)</span></label><input type="password" id="pn" minlength="8" maxlength="200" required autocomplete="new-password"></div>
    <div class="field"><label for="pr">New password again</label><input type="password" id="pr" minlength="8" maxlength="200" required autocomplete="new-password"></div>
    <button class="btn" id="psave">Change password</button></form></div>
    ${!forced && m.role === "admin" ? `<div class="card narrow"><h2>Administration</h2><p class="muted">AI providers, users, invitations and limits. You will be asked to sign in again with a two-factor code.</p><a class="btn ghost" href="/admin">Open the admin panel</a></div>` : ""}`;
  if (!forced) $("#ssave").onclick = async () => {
    await api("/api/me", { method: "PATCH", json: { name: $("#sn").value, institution: $("#si").value, email_alerts: $("#se").checked } });
    state.me = await api("/api/me"); $("#username").textContent = state.me.name; toast("Saved.");
  };
  $("#pwf").onsubmit = async (e) => {
    e.preventDefault();
    if ($("#pn").value !== $("#pr").value) return toast("The two new passwords don't match.", true);
    const b = $("#psave"); busy(b, true, "Saving…");
    try {
      await api("/api/auth/password", { method: "POST", json: { current_password: $("#pc").value, new_password: $("#pn").value } });
      state.me = await api("/api/me");
      toast("Password changed.");
      if (forced) location.hash = "#/"; else { $("#pwf").reset(); busy(b, false); }
    } catch (err) { toast(err.message, true); busy(b, false); }
  };
}

/* ------------------------------------------------------------------ privacy */
function viewPrivacy() {
  const names = state.status.providers || [];
  app.innerHTML = `<article class="privacy${state.me ? "" : " panel-wrap landing"}">${window.PRIVACY || ""}
    <h3>AI services in use now</h3><p>${state.status.demo_mode ? "None: the site is in demo mode." : names.length ? names.map(esc).join(", ") : "None set up yet."}</p>
    <p><a href="#/">Back to Casewright</a></p></article>`;
}

/* ------------------------------------------------------------------ help */
function viewHelp(section) {
  const H = window.HELP || [];
  const cur = H.find((h) => h.id === section) || H[0];
  app.innerHTML = `${hero("Help and guide")}<div class="help"><aside>${H.map((h) => `<a href="#/help/${h.id}" class="${h.id === cur.id ? "on" : ""}">${esc(h.title)}</a>`).join("")}</aside>
    <article class="card">${cur.html}</article></div>`;
}

router();
