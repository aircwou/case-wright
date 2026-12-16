"use strict";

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
