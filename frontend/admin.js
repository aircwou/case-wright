/* Casewright administration page. No build step; no inline handlers (Content-Security-Policy).
   All server text is inserted as text nodes, never as HTML. */
"use strict";

const app = document.getElementById("app");
const dialog = document.getElementById("dialog");
const reauthDialog = document.getElementById("reauth");
let me = null;

/* ------------------------------------------------------------------ helpers */
// append() and replaceChildren() turn an array into the text "[object …]", so flatten first.
const nodes = (list) => list.flat(Infinity).filter((c) => c !== null && c !== undefined && c !== false);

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

const button = (label, onclick, cls = "ghost small") => h("button", { type: "button", class: "btn " + cls, onclick: (e) => run(e.currentTarget, onclick) }, label);
const when = (t) => (t ? new Date(t * 1000).toLocaleString(undefined, { dateStyle: "medium", timeStyle: "short" }) : "never");
const number = (n) => Number(n || 0).toLocaleString();
const pill = (text, cls = "") => h("span", { class: "pill " + cls }, text);
const field = (label, input, hint) => h("div", { class: "field" }, h("label", { for: input.id }, label, hint ? h("span", { class: "hint" }, " " + hint) : null), input);
const input = (id, props = {}) => h("input", { id, name: id, type: "text", ...props });
const checkbox = (id, label, checked) => {
  const box = h("input", { id, type: "checkbox" });
  box.checked = checked;
  return [h("label", { class: "inline", for: id }, box, label), box];
};
const table = (headings, rows, empty) => rows.length
  ? h("div", { class: "table-wrap" }, h("table", { class: "list" },
    h("thead", null, h("tr", null, headings.map((t) => h("th", null, t)))),
    h("tbody", null, rows.map((r) => h("tr", null, r.map((c, i) => {
      const td = c instanceof HTMLTableCellElement ? c : h("td", null, c);
      td.setAttribute("data-label", headings[i]); // shown on phones, where rows are stacked
      return td;
    }))))))
  : h("p", { class: "muted" }, empty);
const wrapCell = (text) => h("td", { class: "wrap" }, text);

function toast(msg, err = false) {
  const t = document.getElementById("toast");
  t.textContent = msg;
  t.className = "show" + (err ? " err" : "");
  clearTimeout(t._timer);
  t._timer = setTimeout(() => (t.className = ""), err ? 6000 : 3000);
}

/* Run an action from a button: disable it meanwhile and show any error. */
async function run(el, action) {
  if (el) el.disabled = true;
  try { await action(); }
  catch (e) { if (!e.silent) toast(e.message, true); }
  finally { if (el) el.disabled = false; }
}

class Silent extends Error { constructor() { super(""); this.silent = true; } }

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

function openDialog(el, title, ...content) {
  el.replaceChildren(h("h2", null, title), ...nodes(content));
  if (!el.open) el.showModal();
}

/* Resolves once the password has been accepted again. */
function askPassword() {
  return new Promise((resolve, reject) => {
    let confirmed = false;
    const password = input("reauth-password", { type: "password", autocomplete: "current-password", required: true, maxlength: 200 });
    const problem = h("p", { class: "error", role: "alert" });
    const form = h("form", {
      onsubmit: async (e) => {
        e.preventDefault();
        try {
          await api("/reauth", { method: "POST", body: { password: password.value } });
          confirmed = true;
          reauthDialog.close();
        } catch (err) { problem.textContent = err.message; password.value = ""; }
      },
    },
      h("p", null, "This change needs your password again."),
      field("Password", password), problem,
      h("div", { class: "actions" }, h("button", { type: "submit", class: "btn" }, "Confirm"),
        h("button", { type: "button", class: "btn ghost", onclick: () => reauthDialog.close() }, "Cancel")));
    reauthDialog.addEventListener("close", () => {
      reauthDialog.replaceChildren();
      confirmed ? resolve() : reject(new Silent());
    }, { once: true });
    openDialog(reauthDialog, "Confirm it's you", form);
    password.focus();
  });
}

/* A value the server will not show again. */
function showOnce(title, text, items) {
  openDialog(dialog, title, h("p", null, text),
    items.map(([label, value]) => h("div", { class: "field" }, h("label", null, label), h("code", { class: "once" }, value),
      h("div", { class: "actions" }, button("Copy", async () => { await navigator.clipboard.writeText(value); toast("Copied."); })))),
    h("div", { class: "actions" }, button("Done", async () => dialog.close(), "")));
}
dialog.addEventListener("close", () => dialog.replaceChildren());

/* ------------------------------------------------------------------ sign-in */
function showLogin(message = "") {
  me = null;
  if (dialog.open) dialog.close();
  if (reauthDialog.open) reauthDialog.close();
  document.getElementById("topbar").hidden = true;
  const email = input("email", { type: "email", autocomplete: "username", required: true, maxlength: 200 });
  const password = input("password", { type: "password", autocomplete: "current-password", required: true, maxlength: 200 });
  const code = input("code", { inputmode: "numeric", autocomplete: "one-time-code", required: true, maxlength: 7 });
  const problem = h("p", { class: "error", role: "alert" }, message);
  const submit = h("button", { type: "submit", class: "btn big" }, "Sign in");
  const form = h("form", {
    class: "card login",
    onsubmit: async (e) => {
      e.preventDefault();
      submit.disabled = true;
      try {
        await api("/login", { method: "POST", body: { email: email.value, password: password.value, code: code.value.replace(/\s/g, "") } });
        await start();
      } catch (err) {
        problem.textContent = err.message;
        code.value = "";
        submit.disabled = false;
      }
    },
  },
    h("h1", null, "Administrator sign-in"),
    field("Email", email), field("Password", password), field("Two-factor code", code, "6 digits from your authenticator app"),
    problem, h("div", { class: "actions" }, submit, h("a", { href: "/" }, "Back to Casewright")));
  app.replaceChildren(h("div", { class: "panel-wrap landing" }, h("div", { class: "panel login-panel" }, form)));
  email.focus();
}

document.getElementById("logout").addEventListener("click", () => run(null, async () => {
  await api("/logout", { method: "POST" });
  showLogin("You are signed out.");
}));

/* Change the signed-in administrator's own password. The other sessions of this account end. */
function showChangePassword() {
  const current = input("pw-current", { type: "password", autocomplete: "current-password", required: true, maxlength: 200 });
  const next = input("pw-new", { type: "password", autocomplete: "new-password", required: true, minlength: 8, maxlength: 200 });
  const again = input("pw-again", { type: "password", autocomplete: "new-password", required: true, minlength: 8, maxlength: 200 });
  const problem = h("p", { class: "error", role: "alert" });
  const form = h("form", {
    onsubmit: async (e) => {
      e.preventDefault();
      problem.textContent = "";
      if (next.value !== again.value) { problem.textContent = "The two new passwords don't match."; return; }
      try {
        await api("/password", { method: "POST", body: { current_password: current.value, new_password: next.value } });
        dialog.close();
        toast("Password changed. Your other sessions were signed out.");
      } catch (err) {
        if (err.silent) return;
        problem.textContent = err.message;
        current.value = "";
      }
    },
  },
    h("p", { class: "muted" }, "Changing it signs you out on your other devices."),
    field("Current password", current),
    field("New password", next, "(at least 8 characters, not a common one)"),
    field("New password again", again), problem,
    h("div", { class: "actions" }, h("button", { type: "submit", class: "btn" }, "Change password"),
      h("button", { type: "button", class: "btn ghost", onclick: () => dialog.close() }, "Cancel")));
  openDialog(dialog, "Change your password", form);
  current.focus();
}

document.getElementById("changePw").addEventListener("click", showChangePassword);

/* ------------------------------------------------------------------ sections */
const stat = (label, value) => h("div", { class: "stat" }, h("strong", null, String(value)), h("span", { class: "muted small" }, label));

async function viewOverview() {
  const o = await api("/overview");
  const scan = o.last_scan;
  return [
    h("div", { class: "head" }, h("h1", null, "Overview")),
    o.demo_mode ? h("p", { class: "warn" }, "Demo mode is on: people see sample cases and no AI service is called. To change this, ",
      h("a", { href: "#providers" }, "add an AI provider"), " or see ", h("a", { href: "#settings" }, "Settings"), ".") : null,
    h("div", { class: "stats" },
      stat("Users", o.users.total), stat("Disabled users", o.users.disabled), stat("Administrators", o.users.admins),
      stat("Cases", o.cases.total), stat("Queued", o.cases.queued), stat("Being written", o.cases.running),
      stat("Ready", o.cases.ready), stat("Failed", o.cases.failed)),
    h("div", { class: "card" },
      h("p", null, "Database: " + (o.database === "postgres" ? "PostgreSQL" : "SQLite")),
      h("p", null, scan
        ? `Last news scan: ${when(scan.started_at)}, ${scan.finished_at ? `finished, ${number(scan.items_flagged)} idea(s) flagged` : "not finished"}.`
        : "No news scan has run yet."),
      scan && scan.error ? h("p", { class: "error" }, scan.error) : null),
  ];
}

const TASKS = { writing: "Content", screening: "News screening" };
// Several entries can share a service name (one per model), so name the model too.
const label = (p) => (p.model_writing ? `${p.name}: ${p.model_writing}` : p.name);
const inOrder = (providers, task) => providers.filter((p) => p[task + "_priority"] !== null)
  .sort((a, b) => a[task + "_priority"] - b[task + "_priority"] || a.created_at - b.created_at);

function orderCard(providers, task) {
  const list = inOrder(providers, task);
  const move = (i, step) => async () => {
    const ids = list.map((p) => p.id);
    [ids[i], ids[i + step]] = [ids[i + step], ids[i]];
    await api("/providers/order", { method: "PUT", body: { task, ids } });
    await render();
  };
  return h("div", { class: "card" }, h("h2", null, TASKS[task] + " order"),
    list.length ? h("ol", { class: "order" }, list.map((p, i) => {
      const up = button("Up", move(i, -1));
      const down = button("Down", move(i, 1));
      up.setAttribute("aria-label", `Move ${label(p)} up`);
      down.setAttribute("aria-label", `Move ${label(p)} down`);
      up.hidden = i === 0;
      down.hidden = i === list.length - 1;
      return h("li", null, h("span", null, `${i + 1}. ${label(p)}`), !p.enabled ? pill("off") : null, !p.has_key ? pill("no key", "failed") : null, up, down);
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
  return h("div", { class: "card" }, h("h3", null, job.label),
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
      return h("li", null, h("span", null, `${i + 1}. ${label(p)}`), !p.enabled ? pill("off") : null, !p.has_key ? pill("no key", "failed") : null, up, remove);
    })) : h("p", { class: "muted small" }, "Uses the content order."),
    others.length ? add : null);
}

function providerCard(p, steps = []) {
  const test = p.last_test_at === null ? pill("not tested") : p.last_test_ok ? pill("test passed", "ready") : pill("test failed", "failed");
  const row = (label, value) => [h("dt", null, label), h("dd", null, value)];
  return h("div", { class: "card provider" },
    h("h3", null, label(p)), pill(p.enabled ? "on" : "off", p.enabled ? "ready" : ""), " ", test,
    h("dl", null,
      row("Service", p.kind), row("Address", p.base_url),
      row("API key", p.has_key ? (p.key_last4 ? "stored, ends in " + p.key_last4 : "stored") : "none"),
      row("Model", p.model_writing || "not set"),
      row("Screening model", p.model_screening || (p.model_writing ? "same as writing" : "not set")),
      row("Used for", [...Object.keys(TASKS).filter((t) => p[t + "_priority"] !== null).map((t) => TASKS[t]), ...steps].map((t) => t.toLowerCase()).join(", ") || "nothing"),
      p.used_today === undefined ? null : row("Requests, last 24 hours",
        number(p.used_today) + (p.limit_in_force ? ` (limit ${number(p.limit_in_force)})` : "")),
      p.last_test_at ? row("Last test", when(p.last_test_at) + (p.last_test_error ? ": " + p.last_test_error : "")) : null),
    h("div", { class: "btns" },
      button("Test connection", async () => {
        toast("Testing " + label(p) + "…");
        const r = await api(`/providers/${encodeURIComponent(p.id)}/test`, { method: "POST" });
        await render();
        toast(r.ok ? `${label(p)} answered in ${number(r.latency_ms)} ms.` : r.error || "The test failed.", !r.ok);
      }),
      button("Edit", async () => providerForm(p)),
      button(p.enabled ? "Switch off" : "Switch on", async () => {
        await api(`/providers/${encodeURIComponent(p.id)}`, { method: "PATCH", body: { enabled: !p.enabled } });
        await render();
      }),
      button("Remove", async () => {
        if (!confirm(`Remove ${label(p)} and its stored key?`)) return;
        await api(`/providers/${encodeURIComponent(p.id)}`, { method: "DELETE" });
        await render();
      })));
}

let presets = [];
let providerCache = [];
let hasLimits = false;  // false while a server from before daily limits is still running

/* Add (no argument) or edit a provider. The stored key is never sent to the page. */
function providerForm(p) {
  const kind = h("select", { id: "p-kind", disabled: !!p }, presets.map((x) => h("option", { value: x.kind }, x.name)));
  if (p) kind.value = p.kind;
  const name = input("p-name", { maxlength: 80, value: p ? p.name : "" });
  const url = input("p-url", { type: "url", maxlength: 300, placeholder: "https://…", value: p ? p.base_url : "" });
  const key = input("p-key", { type: "password", autocomplete: "new-password", maxlength: 500, spellcheck: "false" });
  const writing = input("p-writing", { maxlength: 200, value: p ? p.model_writing : "" });
  const screening = input("p-screening", { maxlength: 200, value: p ? p.model_screening : "" });
  const maxIn = input("p-maxin", { type: "number", min: 1000, max: 2000000, value: (p && p.max_input_chars) || "" });
  const maxOut = input("p-maxout", { type: "number", min: 256, max: 200000, value: (p && p.max_output_tokens) || "" });
  const dailyLimit = input("p-daily", { type: "number", min: 1, max: 1000000, value: (p && p.daily_limit) || "" });
  const [forWritingRow, forWriting] = checkbox("p-for-writing", "Content: cases and study materials", p ? p.writing_priority !== null : true);
  const [forScreeningRow, forScreening] = checkbox("p-for-screening", "Use for news screening", p ? p.screening_priority !== null : true);
  const [enabledRow, enabled] = checkbox("p-enabled", "Switched on", p ? p.enabled : false);
  const [removeRow, removeKey] = checkbox("p-remove-key", "Remove the stored key", false);
  const urlField = field("Address", url, p ? "changing it needs the API key again" : "public https address of an OpenAI-compatible API");
  const keyField = field("API key", key, p && p.has_key ? "leave empty to keep the stored key" : "stored encrypted and never shown again");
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
  const radio = (value, label) => {
    const r = h("input", { type: "radio", name: "p-keymode", id: "p-keymode-" + value, value });
    return [h("label", { class: "inline", for: r.id }, r, label), r];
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
    keyLabel.classList.toggle("sr-only", choice);  // the group above already says "API key"
  };
  for (const el of [useSaved, useNew]) el.addEventListener("change", syncKey);
  url.addEventListener("input", syncKey);

  const more = h("textarea", { id: "p-more", rows: 4, maxlength: 4000, spellcheck: "false", placeholder: "another-model:free\nand-another:free" });
  const moreField = field("More models from this service", more, "optional: one model ID per line. Each becomes its own entry with the same key");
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
  const problem = h("p", { class: "error", role: "alert" });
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
        toast(p ? "Saved. The change applies to the next AI call."
          : created > 1 ? `Added ${created} models with one key. Test each connection, then switch them on.` : "Added. Test the connection, then switch it on.");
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
    field("Service", kind), field("Name", name, "shown to users as the service receiving their material"), urlField,
    keyChoice, keyField,
    p && p.has_key ? removeRow : null,
    field("Model", writing, "model ID exactly as the service writes it"),
    p ? null : moreField,
    field("Screening model", screening, "optional"),
    forWritingRow, forScreeningRow, enabledRow,
    hasLimits ? field("Daily request limit", dailyLimit, "optional: the next provider is used once this many requests were sent in 24 hours") : null,
    h("details", null, h("summary", null, "Size limits (optional)"),
      field("Longest input, in characters", maxIn), field("Longest reply, in tokens", maxOut)),
    problem,
    h("div", { class: "actions" }, submit, cancel));
  openDialog(dialog, p ? "Edit " + p.name : "Add an AI provider", form);
}

async function viewProviders() {
  const data = await api("/providers");
  presets = data.presets;
  providerCache = data.providers;
  hasLimits = !!data.jobs;
  return [
    h("div", { class: "head" }, h("h1", null, "AI providers"), button("Add provider", async () => providerForm(), "")),
    h("p", { class: "warn" }, "Users' material is sent to these services. Free tiers may keep it or use it for training (Google's unpaid Gemini terms say so, and restrict users in the EEA, UK and Switzerland). Check each service's terms."),
    h("div", { class: "row" }, orderCard(data.providers, "writing"),
      (data.jobs || []).filter((job) => job.id === "visual").map((job) => jobCard(data.providers, job, data.routes[job.id] || [])),
      orderCard(data.providers, "screening")),
    data.jobs && data.providers.length ? [
      h("h2", null, "Order for each step (optional)"),
      h("p", { class: "muted small" }, "A step tries its own providers first, then the content order. Each model is its own entry. When you add a model for a service that already has a key, choose \"Use a key already saved\", or list several models at once. Entries that share a key share the daily count, and the smallest limit applies."),
      h("div", { class: "jobs" }, data.jobs.filter((job) => job.id !== "visual").map((job) => jobCard(data.providers, job, data.routes[job.id] || []))),
    ] : null,
    data.providers.length ? data.providers.map((p) => providerCard(p,
      (data.jobs || []).filter((job) => (data.routes[job.id] || []).includes(p.id)).map((job) => job.label))) : h("div", { class: "card empty" }, "No provider yet. Add one, test it, then switch it on."),
  ];
}

async function viewUsers() {
  const { users } = await api("/users");
  const act = (u, path, message) => async () => {
    await api(`/users/${encodeURIComponent(u.id)}${path}`, { method: "POST" });
    toast(message);
  };
  const rows = users.map((u) => {
    const self = u.id === me.id;
    return [
      wrapCell([h("strong", null, u.name), h("br"), u.email, u.institution ? [h("br"), h("span", { class: "muted" }, u.institution)] : null]),
      [u.role === "admin" ? pill("admin", "running") : "user", " ", u.disabled ? pill("disabled", "failed") : null, u.must_change_password ? pill("must change password") : null],
      number(u.cases), when(u.created_at), when(u.last_login_at),
      h("div", { class: "btns" },
        self ? h("span", { class: "muted" }, "you") : button(u.disabled ? "Enable" : "Disable", async () => {
          if (!u.disabled && !confirm(`Disable ${u.email}? They are signed out at once.`)) return;
          await api(`/users/${encodeURIComponent(u.id)}`, { method: "PATCH", body: { disabled: !u.disabled } });
          await render();
        }),
        self || u.role === "admin" ? null : button("Reset password", async () => {
          if (!confirm(`Replace the password of ${u.email} with a temporary one?`)) return;
          const r = await api(`/users/${encodeURIComponent(u.id)}/reset-password`, { method: "POST" });
          await render();
          showOnce("Temporary password", r.emailed ? `Emailed to ${u.email}. It is also shown here, only now, and they must change it when they sign in.` : `Email did not send${r.email_error ? " (" + r.email_error + ")" : ""}. Give this to ${u.email} privately. It is shown only now, and they must change it when they sign in.`, [["Temporary password", r.temporary_password]]);
        }),
        button(self ? "End my other sessions" : "End sessions", act(u, "/end-sessions", "Sessions ended."))),
    ];
  });
  return [
    h("div", { class: "head" }, h("h1", null, "Users")),
    h("p", { class: "muted small" }, "Administrators are added and removed with the command line tool."),
    h("div", { class: "card" }, table(["Person", "Role", "Cases", "Joined", "Last sign-in", "Actions"], rows, "No users.")),
  ];
}

async function viewInvitations() {
  const { invitations } = await api("/invitations");
  const email = input("i-email", { type: "email", maxlength: 200 });
  const note = input("i-note", { maxlength: 200 });
  const uses = input("i-uses", { type: "number", min: 1, max: 1000, value: 1, required: true });
  const days = input("i-days", { type: "number", min: 1, max: 365, value: 14, required: true });
  const form = h("form", {
    class: "card",
    onsubmit: (e) => {
      e.preventDefault();
      run(e.submitter, async () => {
        const body = { note: note.value, max_uses: Number(uses.value), expires_days: Number(days.value) };
        if (email.value.trim()) body.email = email.value.trim();
        const r = await api("/invitations", { method: "POST", body });
        await render();
        showOnce("Invitation created", r.emailed ? `Emailed to ${r.email}. The link and code are also shown here, only now.` : r.email_error ? `Email did not send (${r.email_error}). Send one of these to the person yourself. They are shown only now.` : "Send one of these to the person. They are shown only now.", [["Link", r.link], ["Code", r.code]]);
      });
    },
  },
    h("h2", null, "New invitation"),
    h("div", { class: "row" }, field("Email", email, "optional: only this address can use it"), field("Note", note, "optional")),
    h("div", { class: "row" }, field("Number of uses", uses), field("Valid for (days)", days)),
    h("button", { type: "submit", class: "btn" }, "Create invitation"));
  const rows = invitations.map((i) => [
    i.code_hint + "…", wrapCell(i.email || "any address"), wrapCell(i.note), `${i.uses} of ${i.max_uses}`,
    i.expires_at ? when(i.expires_at) : "no end date",
    i.active ? pill("active", "ready") : pill(i.revoked ? "revoked" : "used up or expired"),
    i.active ? button("Revoke", async () => {
      await api(`/invitations/${encodeURIComponent(i.id)}`, { method: "DELETE" });
      await render();
    }) : null,
  ]);
  return [h("div", { class: "head" }, h("h1", null, "Invitations")), form,
    h("div", { class: "card" }, table(["Code starts", "For", "Note", "Used", "Expires", "State", ""], rows, "No invitations yet."))];
}

const LIMITS = {
  limit_cases_per_user_day: "Cases per person",
  limit_cases_global_day: "Cases, everyone together",
  limit_active_cases_per_user: "Cases in progress per person",
  limit_refines_per_user_day: "Refinements per person",
  limit_refines_global_day: "Refinements, everyone together",
  limit_materials_per_user_day: "Learning materials per person",
  limit_materials_global_day: "Learning materials, everyone together",
  limit_arena_per_user_day: "Case Arena games per person",
  limit_arena_global_day: "Case Arena games, everyone together",
  limit_scans_per_user_day: "News scans per person",
  limit_scans_global_day: "News scans, everyone together",
  limit_source_reads_per_user_day: "Source reads per person",
  limit_source_reads_global_day: "Source reads, everyone together",
};

async function viewSettings() {
  const { settings } = await api("/settings");
  const select = (id, options, value) => {
    const el = h("select", { id }, options.map(([v, label]) => h("option", { value: v }, label)));
    el.value = value;
    return el;
  };
  const registration = select("s-registration", [["invite", "Invitation code needed"], ...(settings.domain_registration_allowed ? [["domain", "Allowed email domains, or an invitation"]] : []), ["open", "Anyone can register"], ["closed", "Closed"]], settings.registration_mode);
  if (!registration.value) registration.value = "invite";  // a saved "domain" mode the server no longer allows
  const domains = h("textarea", { id: "s-domains", placeholder: "university.edu" });
  domains.value = settings.allowed_email_domains.join("\n");
  const demo = select("s-demo", [["auto", "Automatic (demo only while no AI is set up)"], ["on", "On: sample content, no AI calls"], ["off", "Off"]], settings.demo_mode);
  const [emailRow, emailOn] = checkbox("s-email", "Send emails (invitations, temporary passwords, alerts)", settings.email_enabled);
  const limits = Object.entries(LIMITS).map(([key, label]) => [key, label, input("s-" + key, { type: "number", min: 0, max: 1000000, required: true, value: settings[key] })]);
  const form = h("form", {
    onsubmit: (e) => {
      e.preventDefault();
      run(e.submitter, async () => {
        const body = {
          registration_mode: registration.value,
          allowed_email_domains: domains.value.split(/[\s,;]+/).filter(Boolean),
          demo_mode: demo.value,
          email_enabled: emailOn.checked,
        };
        for (const [key, , el] of limits) body[key] = Number(el.value);
        await api("/settings", { method: "PATCH", body });
        await render();
        toast("Settings saved.");
      });
    },
  },
    h("div", { class: "card" }, h("h2", null, "Registration"), field("Who can create an account", registration),
      field("Allowed email domains", domains, "one per line")),
    h("div", { class: "card" }, h("h2", null, "Demo mode"), field("Demo mode", demo)),
    h("div", { class: "card" }, h("h2", null, "Email"), emailRow,
      h("p", { class: "muted small" }, "Switch this off while email is not working. Nothing is sent, the admin screen shows invitation links and temporary passwords to pass on by hand, and in-app alerts still work.")),
    h("div", { class: "card" }, h("h2", null, "Limits"), h("p", { class: "muted small" }, "Counted over the last 24 hours. 0 blocks the action."),
      h("div", { class: "row" }, limits.map(([, label, el]) => field(label, el)))),
    h("button", { type: "submit", class: "btn" }, "Save settings"));
  return [h("div", { class: "head" }, h("h1", null, "Settings")), form];
}

let usageDays = 7;

async function viewUsage() {
  const u = await api("/usage?days=" + usageDays);
  const days = h("select", { id: "u-days", "aria-label": "Period", onchange: (e) => { usageDays = Number(e.target.value); run(null, render); } },
    [1, 7, 30, 90].map((d) => h("option", { value: d }, d === 1 ? "Last 24 hours" : `Last ${d} days`)));
  days.value = String(usageDays);
  return [
    h("div", { class: "head" }, h("h1", null, "Usage"), h("div", null, days)),
    h("div", { class: "card" }, h("h2", null, "AI calls by provider"),
      table(["Provider", "Calls", "Errors", "Input tokens", "Output tokens"],
        u.by_provider.map((r) => [r.name, number(r.calls), number(r.errors), number(r.input_tokens), number(r.output_tokens)]), "No AI calls in this period.")),
    h("div", { class: "card" }, h("h2", null, "Actions by person"),
      table(["Person", "Cases", "Refinements", "Materials", "Scans", "Source reads"],
        u.by_user.map((r) => [wrapCell(r.email || r.user_id || "system"), number(r.case), number(r.refine), number(r.material), number(r.scan), number(r.source_read)]), "No activity in this period.")),
    h("div", { class: "card" }, h("h2", null, "Recent AI errors"),
      table(["When", "Provider", "Model", "Error"],
        u.recent_errors.map((r) => [when(r.created_at), r.provider, wrapCell(r.model), wrapCell(r.error)]), "No errors in this period.")),
  ];
}

async function viewAudit() {
  const PAGE = 100;
  const body = h("div", { class: "card" });
  let entries = [];
  const load = async () => {
    const before = entries.length ? "&before_id=" + entries[entries.length - 1].id : "";
    const page = (await api(`/audit?limit=${PAGE}${before}`)).entries;
    entries = entries.concat(page);
    body.replaceChildren(table(["When", "Who", "Action", "Target", "Details", "Address"],
      entries.map((e) => [when(e.created_at), wrapCell(e.actor_email), e.action, wrapCell(e.target), wrapCell(Object.keys(e.detail || {}).length ? JSON.stringify(e.detail) : ""), e.ip]),
      "Nothing recorded yet."),
    page.length === PAGE ? h("div", { class: "actions" }, button("Show older", load)) : "");
  };
  await load();
  return [h("div", { class: "head" }, h("h1", null, "Audit log")), body];
}

/* ------------------------------------------------------------------ router */
const VIEWS = { overview: viewOverview, providers: viewProviders, users: viewUsers, invitations: viewInvitations, settings: viewSettings, usage: viewUsage, audit: viewAudit };
let renderCount = 0;

async function render() {
  if (!me) return;
  const section = Object.hasOwn(VIEWS, location.hash.slice(1)) ? location.hash.slice(1) : "overview";
  for (const a of document.querySelectorAll("#nav a")) a.classList.toggle("active", a.getAttribute("href") === "#" + section);
  const mine = ++renderCount;
  const content = await VIEWS[section]();
  if (mine === renderCount && me) app.replaceChildren(...content.flat().filter(Boolean));
}

async function start() {
  try {
    const r = await fetch("/api/admin/me", { credentials: "same-origin" });
    if (!r.ok) return showLogin();
    me = await r.json();
  } catch { return showLogin("The server could not be reached."); }
  document.getElementById("topbar").hidden = false;
  document.getElementById("who").textContent = `${me.email} (session ends ${new Date(me.session_expires_at * 1000).toLocaleTimeString(undefined, { timeStyle: "short" })})`;
  await run(null, render);
  app.focus({ preventScroll: true });
}

window.addEventListener("hashchange", () => run(null, render));
start();
