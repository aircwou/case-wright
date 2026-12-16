"use strict";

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
