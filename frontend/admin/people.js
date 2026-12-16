"use strict";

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
