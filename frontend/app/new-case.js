"use strict";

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

// A made-up story (no real company) for a first try.
const EXAMPLE_ARTICLE = "Harbour Fresh, a regional grocery chain with 40 stores in three coastal states, has watched its loyalty programme lose members for six quarters in a row. The chain launched the programme in 2021 and now counts 1.2 million members, but only 45 percent bought anything in the last 90 days, down from 61 percent two years ago. Last year a national discount rival opened eleven stores within ten kilometres of Harbour Fresh locations and began offering free home delivery. Harbour Fresh's chief customer officer, Meera Rao, has three weeks before the board meets. Her team has proposed three options: refresh the twelve oldest stores at a cost of 90 crore, cut prices on 300 everyday items and accept a lower margin, or launch home delivery from existing stores with a new delivery team. Each option helps one problem and worsens another, and the board has asked her to recommend one.";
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
    box.innerHTML = `<div class="field"><label for="txt">Paste the article text or type your notes</label><textarea id="txt" rows="12" placeholder="Paste text here…" aria-describedby="txt-hint txt-err">${esc(w.text || "")}</textarea><div class="hint" id="txt-hint">At least a few sentences, 200 characters or more.</div>${errSlot("txt")}</div>
      <p><button type="button" class="btn ghost small" id="useExample">${icon("sparkles")} Try an example article</button> <span class="hint">Fills the box with a short made-up story, so you can see how Casewright works.</span></p>`;
    $("#useExample").onclick = () => { $("#txt").value = EXAMPLE_ARTICLE; w.text = EXAMPLE_ARTICLE; setErr("txt", ""); queueDraft(); $("#txt").focus(); announce("An example article was added."); };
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
          <div class="field"><label for="c_course">Course <span class="hint">(remembered for your next case)</span></label><input type="text" id="c_course" placeholder="e.g. Marketing Management, Term 2"></div>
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
  const saved = store.get("defaults") || {};
  const typed = $$("#context [id^=c_], #context input[name=material]");
  const slot = (el) => (el.type === "checkbox" ? "m_" + el.value : el.id);
  w.fields ||= {};
  typed.forEach((el) => {
    const box = el.type === "checkbox", key = slot(el);
    if (key in w.fields) el[box ? "checked" : "value"] = w.fields[key];
    else if (!box && saved[key]) el.value = saved[key]; // the course settings used last time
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
      store.set("defaults", { c_audience: ctx.audience, c_length: ctx.length, c_language: ctx.language, c_course: ctx.course });
      clearTimeout(draftTimer); store.del("draft:" + state.me.id);
      state.wizard = null;
      location.hash = "#/case/" + r.id;
    } catch (e) { toast(e.message, true); busy(b, false); }
  };
}
