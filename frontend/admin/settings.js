"use strict";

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
