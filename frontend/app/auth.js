"use strict";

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
    <p class="muted small auth-note"><a href="#/forgot">Forgot your password?</a></p>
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

async function viewForgot() {
  const nav = state.nav;
  await loadStatus();
  if (nav !== state.nav) return;
  const canEmail = !!state.status.email;
  app.innerHTML = authShell(`<h1>Forgot your password?</h1>
    ${canEmail ? `<p>Enter the email address you signed up with. If an account uses it, we will email you a link to choose a new password. The link works for 30 minutes.</p>
    <form id="f" novalidate>${errSummary()}${formErrorBox()}
    <div class="field"><label for="em">Email</label><input id="em" type="email" autocomplete="email" autocapitalize="none" spellcheck="false" aria-describedby="em-err">${errSlot("em")}</div>
    <button class="btn block">Email me a link</button></form>
    <div id="sent" role="status" tabindex="-1" hidden></div>`
    : `<div class="callout"><div>Password reset by email isn't set up on this server. Please contact your administrator: they can give you a temporary password.</div></div>`}
    <p class="muted auth-note"><a href="#/login">Back to sign in</a></p>`);
  if (!canEmail) return;
  $("#f").onsubmit = async (e) => {
    e.preventDefault(); formError("");
    if (!validateForm([["em", (v) => (!v ? "Enter your email address." : !mailish(v) ? "Enter an email address like name@university.edu." : "")]])) return;
    const b = $("#f button.btn"); busy(b, true, "Sending…");
    try {
      await api("/api/auth/forgot", { method: "POST", json: { email: $("#em").value.trim() } });
      $("#f").hidden = true;
      const done = $("#sent"); done.hidden = false;
      done.innerHTML = `<div class="callout">${icon("check-circle")}<div><b>Check your email.</b> If an account uses that address, a link to choose a new password is on its way. It can take a few minutes; look in your spam folder too.</div></div>`;
      done.focus();
    } catch (err) { formError(err.message); busy(b, false); }
  };
}

function viewReset(token) {
  app.innerHTML = authShell(`<h1>Choose a new password</h1>
    <form id="f" novalidate>${errSummary()}${formErrorBox()}
    ${pwField("pw", "New password", { auto: "new-password", hint: "(at least 8 characters, not a common one)", min: 8 })}
    ${pwField("pr", "New password again", { auto: "new-password", min: 8 })}
    <button class="btn block">Save new password</button></form>
    <p class="muted auth-note"><a href="#/forgot">Ask for a new link</a> · <a href="#/login">Back to sign in</a></p>`);
  $("#f").onsubmit = async (e) => {
    e.preventDefault(); formError("");
    if (!validateForm([["pw", (v) => (v.length < 8 ? "Choose a password of at least 8 characters." : "")],
      ["pr", (v) => (v !== $("#pw").value.trim() ? "The two passwords don't match. Type the same password again." : "")]])) return;
    const b = $("#f button.btn"); busy(b, true, "Saving…");
    try {
      await api("/api/auth/reset", { method: "POST", json: { token, password: $("#pw").value } });
      location.hash = "#/login"; setTimeout(() => toast("Password changed. Sign in with your new password."), 300);
    } catch (err) { formError(err.message); busy(b, false); }
  };
}
