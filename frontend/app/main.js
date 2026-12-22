"use strict";

/* ------------------------------------------------------------------ router */
const routes = [
  [/^#\/login$/, viewLogin, true], [/^#\/register(?:\/([^/]+))?$/, viewRegister, true], [/^#\/s\/([^/]+)(?:\/(\w+))?$/, viewShared, true],
  [/^#\/privacy$/, viewPrivacy, true], [/^#\/forgot$/, viewForgot, true], [/^#\/reset\/([\w-]+)$/, (t) => viewReset(t), true],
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
    // Student pages share one heading (the case title), so they are named by the page that is open: "Exhibits · Case title".
    const pageName = h.startsWith("#/s/") && state.student?.pageTitle;
    const h1 = (pageName && app.querySelector?.(".s-page.on h2")) || app.querySelector?.("h1");
    const title = pageName || (h1 ? h1.textContent.trim() : "");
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

router();
