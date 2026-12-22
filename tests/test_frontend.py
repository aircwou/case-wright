"""Front end, Word export, email and deployment files."""
import io
import json
import re
import shutil
import smtplib
import ssl
import subprocess
import textwrap

import docx
import httpx
import pytest
import yaml

from backend.accounts import auth
from backend import config
from backend.core import db, mailer
from backend.cases import export
from backend.web import assets

ROOT = config.ROOT
FRONTEND = ROOT / "frontend"


def read(name):
    return (ROOT / name).read_text(encoding="utf-8")


# --------------------------------------------------------------------------- Word export

def test_export_removes_characters_word_cannot_store():
    bad = "a\x00b\x01c\x0bd\x1fe\ud800f￾"
    pkg = {"blueprint": {"title": "T" + bad, "subtitle": bad},
           "narrative": {"opening": bad, "sections": [{"heading": bad, "body": bad}], "closing": bad},
           "exhibits": {"exhibits": [{"title": bad, "columns": [bad], "rows": [[bad]], "note": bad, "source": bad}],
                        "stakeholders": [{"name": bad, "role": bad, "interests": bad, "position": bad, "quote": bad}]},
           "teaching_note": {"synopsis": bad, "audience": bad, "learning_objectives": [bad],
                             "assignment_questions": [bad], "pre_reading": [bad],
                             "session_plan": [{"segment": bad, "minutes": 5, "questions": [bad], "instructor_notes": bad}],
                             "analysis": [{"question": bad, "model_answer": bad}], "board_plan": bad,
                             "rubric": [{"criterion": bad, "excellent": bad, "adequate": bad, "weak": bad}]}}
    original = json.dumps(pkg)
    data = export.build_docx({"title": bad}, pkg, include_case=True, include_tn=True, author="Prof\x02")
    text = "\n".join(p.text for p in docx.Document(io.BytesIO(data)).paragraphs)
    assert "abc" in text and "Prepared by Prof" in text
    assert json.dumps(pkg) == original  # the stored case is not changed


def test_export_keeps_ordinary_unicode_and_line_breaks():
    pkg = {"narrative": {"opening": "Café ₹5 — 😀\r\nsecond line"}}
    data = export.build_docx({"title": "x"}, pkg)
    text = "\n".join(p.text for p in docx.Document(io.BytesIO(data)).paragraphs)
    assert "Café ₹5 — 😀\nsecond line" in text


# --------------------------------------------------------------------------- email

class FakeSMTP:
    log = []

    def __init__(self, host, port, timeout=None, context=None):
        self.log.append(("connect", type(self).__name__, port, context))

    def __enter__(self):
        return self

    def __exit__(self, *a):
        return False

    def starttls(self, context=None):
        self.log.append(("starttls", context))

    def login(self, user, password):
        self.log.append(("login", user))

    def send_message(self, msg):
        self.log.append(("send", msg))


class FakeSMTPSSL(FakeSMTP):
    pass


@pytest.fixture
def smtp(monkeypatch):
    monkeypatch.delenv("RESEND_API_KEY", raising=False)
    monkeypatch.delenv("EMAIL_FROM", raising=False)
    monkeypatch.setattr(smtplib, "SMTP", FakeSMTP)
    monkeypatch.setattr(smtplib, "SMTP_SSL", FakeSMTPSSL)
    for k, v in {"host": "mail.example", "port": 587, "user": "u", "password": "p", "tls": True,
                 "from": "Casewright <a@example.edu>"}.items():
        monkeypatch.setitem(config.SMTP, k, v)
    FakeSMTP.log = []
    return FakeSMTP.log


def verifies(context):
    return context.verify_mode == ssl.CERT_REQUIRED and context.check_hostname


def test_starttls_verifies_the_certificate(smtp):
    assert mailer.send_email("b@example.edu", "Hi", "text", "<p>html</p>")
    context = next(e[1] for e in smtp if e[0] == "starttls")
    assert verifies(context)


def test_port_465_uses_verified_tls_from_the_start(smtp, monkeypatch):
    monkeypatch.setitem(config.SMTP, "port", 465)
    assert mailer.send_email("b@example.edu", "Hi", "text")
    assert smtp[0][1] == "FakeSMTPSSL" and verifies(smtp[0][3])
    assert not [e for e in smtp if e[0] == "starttls"]


@pytest.mark.parametrize("break_", ["\n", "\r\n", "\x0b", "\x85", " "])
def test_line_breaks_never_reach_the_subject(smtp, break_):
    assert mailer.send_email("b@example.edu", f"Ready: A{break_}Bcc: x@evil.example", "text")
    msg = next(e[1] for e in smtp if e[0] == "send")
    assert msg["Subject"] == "Ready: A Bcc: x@evil.example" and msg["Bcc"] is None


def test_notify_never_raises(smtp, monkeypatch, make_user):
    uid = make_user("n@uni.edu")
    user = db.q1("SELECT * FROM users WHERE id=?", (uid,))

    def boom(*a, **k):
        raise OSError("no network")

    monkeypatch.setattr(smtplib, "SMTP", boom)
    mailer.notify(user, "Line\none", "body\x00", link="#/inbox")
    row = db.q1("SELECT * FROM notifications WHERE user_id=?", (uid,))
    assert row["subject"] == "Line one" and row["body"] == "body" and row["emailed"] == 0
    monkeypatch.setattr(db, "ex", boom)
    mailer.notify(user, "s", "t")


def test_email_api(smtp, monkeypatch, caplog):
    monkeypatch.setitem(config.SMTP, "host", "")
    assert not mailer.email_configured()
    monkeypatch.setenv("RESEND_API_KEY", "re_secret_key_value")
    monkeypatch.setenv("EMAIL_FROM", "Casewright <c@uni.example>")
    assert mailer.email_configured()
    sent = []

    def post(url, **kw):
        sent.append((url, kw))
        return httpx.Response(200 if len(sent) == 1 else 403, json={"message": "re_secret_key_value"})

    monkeypatch.setattr(httpx, "post", post)
    assert mailer.send_email("b@example.edu", "A\nB", "text", "<p>h</p>")
    url, kw = sent[0]
    assert url == "https://api.resend.com/emails" and kw["follow_redirects"] is False
    assert kw["headers"]["Authorization"] == "Bearer re_secret_key_value"
    assert kw["json"] == {"from": "Casewright <c@uni.example>", "to": ["b@example.edu"], "subject": "A B",
                          "text": "text", "html": "<p>h</p>"}
    assert not mailer.send_email("b@example.edu", "s", "t")
    assert "re_secret_key_value" not in caplog.text
    assert not smtp  # SMTP is not touched when the API is configured


# --------------------------------------------------------------------------- front end: content rules

def test_front_end_works_under_a_strict_content_security_policy():
    for name in ["pages/index.html", "app/help.js", "app/styles.css"] + [f"app/{p.name}" for p in (FRONTEND / "app").glob("*.js")]:
        s = (FRONTEND / name).read_text(encoding="utf-8")
        assert not re.search(r"<[^>]*\son[a-z]+\s*=", s), name
        assert "javascript:" not in s, name
        assert "fonts.googleapis" not in s and "@import" not in s, name
        assert not re.search(r"""<(script|link|img|iframe)[^>]+(src|href)=["'](https?:)?//""", s), name
    scripts = re.findall(r"<script([^>]*)>(.*?)</script>", (FRONTEND / "pages" / "index.html").read_text(), re.S)
    assert scripts and all("src=" in attrs and not body.strip() for attrs, body in scripts)


# --------------------------------------------------------------------------- landing page and search engines

def test_landing_page_has_search_details(client):
    page = client.get("/welcome").text
    assert "{{" not in page and f'<link rel="canonical" href="{config.BASE_URL}/">' in page
    assert f'content="{config.BASE_URL}/static/landing/og-image.png"' in page
    assert (FRONTEND / "landing" / "og-image.png").is_file()
    ld = json.loads(re.search(r'<script type="application/ld\+json">(.*?)</script>', page, re.S)[1])
    faq = next(g for g in ld["@graph"] if g["@type"] == "FAQPage")["mainEntity"]
    assert [q["name"] for q in faq] == re.findall(r"<summary>(.*?)</summary>", page)
    for attrs, body in re.findall(r"<script([^>]*)>(.*?)</script>", page, re.S):
        assert "ld+json" in attrs or ("src=" in attrs and not body.strip()) or body == assets.LANDING_FORWARD
    assert not re.search(r"""<(script|img|iframe)[^>]+src=["'](https?:)?//""", page)


def test_main_address_depends_on_sign_in(client, make_user):
    visitor = client.get("/")
    assert '<body class="lp">' in visitor.text and "Cookie" in visitor.headers["vary"]
    assert re.search(r'src="/(static/landing/landing\.js|assets/\w+\.js)', visitor.text) and 'href="/#/' not in visitor.text
    assert '<body class="lp">' not in client.get("/app").text
    client.cookies.set("cw_session", "not-a-session")
    assert '<body class="lp">' in client.get("/").text
    client.cookies.set("cw_session", auth.create_session(make_user("s@uni.edu")))
    assert '<body class="lp">' not in client.get("/").text
    assert '<body class="lp">' in client.get("/welcome").text


def test_robots_and_sitemap(client):
    robots = client.get("/robots.txt")
    assert robots.headers["content-type"].startswith("text/plain")
    assert "Disallow: /admin" in robots.text and f"Sitemap: {config.BASE_URL}/sitemap.xml" in robots.text
    sitemap = client.get("/sitemap.xml")
    assert sitemap.headers["content-type"].startswith("application/xml")
    assert f"<loc>{config.BASE_URL}/</loc>" in sitemap.text


# --------------------------------------------------------------------------- front end: behaviour, run in Node

HARNESS = r"""
const vm = require("vm"), fs = require("fs");
const els = {};
function el(sel) {
  return els[sel] ||= { sel, innerHTML: "", textContent: "", value: "", hidden: false, className: "", style: {}, dataset: {},
    classList: { add() {}, remove() {}, toggle() {} }, addEventListener() {}, focus() {}, reset() {} };
}
const timers = new Map(); let nextTimer = 1;
const calls = [], replies = {};
const ctx = {
  document: { querySelector: el, querySelectorAll: () => [], addEventListener() {}, title: "" },
  window: { addEventListener() {}, scrollTo() {} },
  history: { pushState() {} },
  location: { hash: "#/", origin: "http://x" },
  navigator: {}, console, FormData: class {}, structuredClone, encodeURIComponent, decodeURIComponent,
  setTimeout: (fn, ms) => { timers.set(nextTimer, { fn, ms }); return nextTimer++; },
  clearTimeout: (id) => timers.delete(id),
  setInterval: () => { throw new Error("setInterval must not be used"); },
  fetch: async (path, o) => {
    calls.push(path);
    const [status, body] = replies[path.split("?")[0]] || [200, []];
    return { ok: status < 400, status, headers: { get: (h) => (h === "content-type" ? "application/json" : h === "retry-after" ? "90" : null) },
      json: async () => body, text: async () => "" };
  },
};
vm.createContext(ctx);
replies["/api/status"] = [200, { demo_mode: false, providers: ["OpenRouter", "Google Gemini"], registration: "invite", scan_hours: 6 }];
replies["/api/me"] = [200, { id: "1", name: "Prof A", role: "user", must_change_password: false, unread: 0, institution: "", email: "a@b.c" }];
const settle = () => new Promise((r) => setImmediate(() => setImmediate(r)));
const run = (code) => vm.runInContext(code, ctx);
async function go(hash) { ctx.location.hash = hash; await run("router()"); await settle(); }
const html = () => el("#app").innerHTML;
const polls = () => [...timers.values()].filter((t) => t.ms >= 3000 && t.ms <= 5000).length;
async function main() {
  // The app's scripts, in the order the page loads them.
  const page = fs.readFileSync(process.argv[1] + "/pages/index.html", "utf8");
  for (const [, src] of page.matchAll(/src="\/static\/(app\/(?!theme|materials|styleguide)[\w-]+\.js)"/g))
    run(fs.readFileSync(process.argv[1] + "/" + src, "utf8"));
  await settle(); timers.clear();
  const out = {};
SCENARIO
  process.stdout.write(JSON.stringify(out));
}
main().catch((e) => { console.error(e); process.exit(1); });
"""


def run_js(scenario):
    node = shutil.which("node")
    if not node:
        pytest.skip("Node.js is not installed")
    script = HARNESS.replace("SCENARIO", textwrap.dedent(scenario))
    r = subprocess.run([node, "-e", script, str(FRONTEND)], capture_output=True, text=True, encoding="utf-8", timeout=30)
    assert r.returncode == 0, r.stderr
    return json.loads(r.stdout)


def test_home_page_keeps_a_single_refresh_timer():
    out = run_js("""
    replies["/api/cases"] = [200, [{ id: "c1", title: "T", status: "running", progress: 10, context: {}, updated_at: 1, notice: "Waiting for the provider" }]];
    await go("#/");
    out.notice = html().includes("Waiting for the provider");
    await Promise.all([run("viewHome()"), run("viewHome()"), run("viewHome()")]);
    out.after_repeats = polls();
    for (let i = 0; i < 5; i++) {
      const [id, t] = [...timers.entries()].find(([, t]) => t.ms === 5000);
      timers.delete(id); t.fn(); await settle();
    }
    out.after_ticks = polls();
    const late = run("viewHome()");
    await go("#/help"); await late; await settle();
    out.after_leaving = polls();
    out.stayed_on_help = html().includes("Help and guide");
    """)
    assert out == {"notice": True, "after_repeats": 1, "after_ticks": 1, "after_leaving": 0, "stayed_on_help": True}


def test_shared_view_shows_the_whole_teaching_note():
    out = run_js("""
    replies["/api/shared/tok"] = [200, { title: "T", author: "A", narrative: {}, exhibits: {}, teaching_note: {
      synopsis: "SYN", audience: "AUD", learning_objectives: ["OBJ"], assignment_questions: ["QUESTION"], pre_reading: ["PRE"],
      session_plan: [{ segment: "OPENING", minutes: 10, questions: ["SQ"], instructor_notes: "NOTES" }],
      analysis: [{ question: "AQ", model_answer: "ANSWER" }], quantitative_walkthrough: "QUANT", board_plan: "BOARD",
      epilogue: "EPI", rubric: [{ criterion: "CRIT", excellent: "EXC", adequate: "ADQ", weak: "<img src=x>" }] } }];
    await go("#/s/tok");
    out.html = html();
    """)
    for word in ("SYN", "AUD", "OBJ", "QUESTION", "PRE", "OPENING", "SQ", "NOTES", "ANSWER", "QUANT", "BOARD", "EPI",
                 "CRIT", "EXC", "ADQ", "&lt;img src=x&gt;"):
        assert word in out["html"], word


def test_student_pages_remember_progress_and_sort_exhibits():
    out = run_js("""
    replies["/api/shared/tok"] = [200, { title: "T", author: "A", narrative: { opening: "O" },
      exhibits: { exhibits: [{ title: "E", columns: ["n"], rows: [["1,000"], ["35"]] }] } }];
    await go("#/s/tok");
    out.first = el(".s-count").textContent;
    await go("#/s/tok/exhibits");
    out.second = el(".s-count").textContent;
    out.fetches = calls.filter((p) => p === "/api/shared/tok").length;
    out.pages = [...html().matchAll(/<section class="s-page" data-p="(\\w+)"/g)].map((m) => m[1]);
    const cell = (v) => ({ cells: [{ textContent: v }] });
    let rows = [cell("1,000"), cell("35"), cell("310")], attrs = {};
    const body = { get rows() { return rows; }, append: (...r) => { rows = r; } };
    const th = { cellIndex: 0, parentElement: { querySelectorAll: () => [] }, closest: () => ({ tBodies: [body] }),
      getAttribute: (k) => attrs[k], setAttribute: (k, v) => { attrs[k] = v; }, removeAttribute: (k) => { delete attrs[k]; } };
    ctx.th = th;
    const order = () => { run("sortTable(th)"); return rows.map((x) => x.cells[0].textContent).join(" "); };
    out.sorted = [order(), order(), order()];
    """)
    assert out["first"] == "Page 1 of 4 \u00b7 1 finished" and out["second"] == "Page 3 of 4 \u00b7 2 finished"
    assert out["fetches"] == 1  # changing page does not load the case again
    assert out["pages"] == ["start", "case", "exhibits", "decide"]
    assert out["sorted"] == ["35 310 1,000", "1,000 310 35", "1,000 35 310"]


def test_registration_password_change_and_notices():
    out = run_js("""
    await go("#/register/abc%20123");
    out.invite = html().includes('value="abc 123"');
    replies["/api/status"] = [200, { registration: "closed" }];
    await go("#/register");
    out.closed = html().includes("Registration is closed") && !html().includes("<form");
    replies["/api/status"] = [200, { demo_mode: false, providers: ["OpenRouter", "Google Gemini"] }];
    await go("#/new");
    out.names = html().includes("OpenRouter, Google Gemini") && html().includes("European Economic Area");
    run("state.me = null");
    replies["/api/me"] = [200, { name: "P", role: "admin", must_change_password: true, institution: "", email: "a@b.c" }];
    await go("#/cases");
    out.forced_to = ctx.location.hash;
    await go("#/settings");
    out.forced_view = html().includes("Choose a new password") && !html().includes('id="sn"');
    replies["/api/x"] = [429, {}];
    out.limit = await run('api("/api/x").catch((e) => e.message)');
    replies["/api/x"] = [413, null];
    out.large = await run('api("/api/x").catch((e) => e.message)');
    """)
    assert out["invite"] and out["closed"] and out["names"] and out["forced_view"]
    assert out["forced_to"] == "#/settings"
    assert "90 seconds" in out["limit"] and "too large" in out["large"]


def test_case_notices_are_shown():
    out = run_js("""
    replies["/api/cases/c1"] = [200, { id: "c1", title: "T", status: "running", stage: "Writing the case narrative", progress: 40, notice: "PROVIDER BUSY" }];
    await go("#/case/c1");
    out.progress = html().includes("PROVIDER BUSY");
    out.timers = polls();
    replies["/api/cases/c1"] = [200, { id: "c1", title: "T", status: "ready", context: {}, notice: "", package: { notices: ["SOURCE SUMMARISED"] } }];
    await go("#/case/c1");
    out.ready = html().includes("SOURCE SUMMARISED");
    out.timers_after = polls();
    """)
    assert out == {"progress": True, "timers": 1, "ready": True, "timers_after": 0}


def test_news_case_source_tab_and_package_numbers():
    out = run_js("""
    run("state.pkg = { teaching_note: { session_plan: [{ minutes: '<img src=x>' }, { minutes: 5 }] }, quality: { overall_score: '<img src=y>' } }");
    const source = (kind, ref) => {
      run("state.case = " + JSON.stringify({ source_kind: kind, source_ref: ref, source_text: "" }));
      run('drawPane("source")');
      return el("#pane").innerHTML;
    };
    out.news = source("event", JSON.stringify({ title: "Big <News>", url: "https://news.example/a" }));
    out.unsafe = source("event", JSON.stringify({ title: "T", url: "javascript" + ":alert(1)" }));
    out.broken = source("event", "not json");
    out.link = source("url", "https://site.example/story");
    run('drawPane("tn")'); out.tn = el("#pane").innerHTML;
    run('drawPane("quality")'); out.quality = el("#pane").innerHTML;
    out.local = run('localTimes("Writing will continue at about 12:30 UTC on 04 Dec. Saved.")');
    """)
    assert '<a href="https://news.example/a"' in out["news"] and ">Big &lt;News&gt;</a>" in out["news"]
    assert "news event" in out["news"] and "{" not in out["news"].split("<h3>")[0]
    assert "<a " not in out["unsafe"] and "not json" in out["broken"]
    assert '<a href="https://site.example/story"' in out["link"]
    assert "<img" not in out["tn"] and "Session plan (5 minutes)" in out["tn"]
    assert "<img" not in out["quality"]
    assert "UTC" not in out["local"] and out["local"].startswith("Writing will continue at about ")
    assert out["local"].endswith(". Saved.")


def test_saving_reads_fields_inside_collapsed_sections():
    # As in browsers, a field inside a closed <details> has no innerText until the section is opened.
    out = run_js("""
    const details = { open: false };
    const field = { dataset: { path: "blueprint.decision_question" }, get innerText() { return details.open ? "KEEP ME" : ""; } };
    ctx.document.querySelectorAll = (s) => s === "#pane details:not([open])" ? [details] : s === "#pane [data-path]" ? [field] : [];
    out.fields = run("editedFields()");
    out.closed_again = !details.open;
    """)
    assert out == {"fields": [["blueprint.decision_question", "KEEP ME"]], "closed_again": True}


# A DOM just large enough for admin.js. Like the real one, it turns anything that is not a node into text.
ADMIN_HARNESS = r"""
const vm = require("vm"), fs = require("fs");
class Node {
  constructor(tag) { this.tag = tag; this.children = []; this.attrs = {}; this.listeners = {}; this.value = ""; this.open = false; }
  append(...c) { this.children.push(...c.map((x) => (x instanceof Node ? x : String(x)))); }
  replaceChildren(...c) { this.children = []; this.append(...c); }
  setAttribute(k, v) { this.attrs[k] = v; if (k === "id") this.id = v; if (k === "value") this.value = v; }
  getAttribute(k) { return this.attrs[k]; }
  addEventListener(k, fn) { this.listeners[k] = fn; }
  showModal() { this.open = true; }
  close() { this.open = false; }
  focus() {}
  get textContent() { return this.children.map((c) => (c instanceof Node ? c.textContent : c)).join(" "); }
  set textContent(t) { this.children = [String(t)]; }
  all(tag) { return this.children.filter((c) => c instanceof Node).flatMap((c) => (c.tag === tag ? [c] : []).concat(c.all(tag))); }
}
const byId = {};
const replies = {
  "/api/admin/me": { id: "a", email: "admin@uni.example", session_expires_at: 2000000000 },
  "/api/admin/overview": { users: {}, cases: {} },
  "/api/admin/invitations": { invitations: [], code: "THE-CODE", link: "https://x.example/#/register/THE-CODE" },
  "/api/admin/users": { users: [{ id: "u", name: "Prof U", email: "u@uni.example", institution: "THE INSTITUTE", role: "user", cases: 0 }] },
  "/api/admin/users/u/reset-password": { temporary_password: "TEMP-PASSWORD" },
};
const ctx = {
  document: { getElementById: (id) => (byId[id] ||= new Node(id)), createElement: (tag) => new Node(tag), querySelectorAll: () => [] },
  window: { addEventListener() {} }, location: { hash: "" }, navigator: {}, console, setTimeout, clearTimeout,
  HTMLTableCellElement: class {}, confirm: () => true,
  fetch: async (path) => ({ ok: true, status: 200, headers: { get: () => "application/json" }, json: async () => replies[path.split("?")[0]] }),
};
vm.createContext(ctx);
const settle = () => new Promise((r) => setImmediate(() => setImmediate(r)));
async function main() {
  const page = fs.readFileSync(process.argv[1] + "/pages/admin.html", "utf8");
  for (const [, src] of page.matchAll(/src="\/static\/(admin\/[\w-]+\.js)"/g))
    vm.runInContext(fs.readFileSync(process.argv[1] + "/" + src, "utf8"), ctx);
  await settle();
  const app = byId.app, dialog = byId.dialog, out = {};
  const section = async (name) => { ctx.location.hash = "#" + name; await vm.runInContext("render()", ctx); };
  const shown = () => ({ text: dialog.textContent, values: dialog.all("code").map((c) => c.textContent),
    buttons: dialog.all("button").map((b) => b.textContent) });

  await section("invitations");
  app.all("form")[0].listeners.submit({ preventDefault() {}, submitter: null });
  await settle();
  out.invitation = shown();

  await section("users");
  out.users = app.textContent;
  const reset = app.all("button").find((b) => b.textContent === "Reset password");
  reset.listeners.click({ currentTarget: reset });
  await settle();
  out.reset = shown();
  process.stdout.write(JSON.stringify(out));
}
main().catch((e) => { console.error(e); process.exit(1); });
"""


def test_admin_shows_invitation_codes_and_temporary_passwords():
    node = shutil.which("node")
    if not node:
        pytest.skip("Node.js is not installed")
    r = subprocess.run([node, "-e", ADMIN_HARNESS, str(FRONTEND)], capture_output=True, text=True, encoding="utf-8", timeout=30)
    assert r.returncode == 0, r.stderr
    out = json.loads(r.stdout)
    assert out["invitation"]["values"] == ["https://x.example/#/register/THE-CODE", "THE-CODE"]
    assert out["invitation"]["buttons"] == ["Copy", "Copy", "Done"]
    assert out["reset"]["values"] == ["TEMP-PASSWORD"] and out["reset"]["buttons"] == ["Copy", "Done"]
    assert "THE INSTITUTE" in out["users"]
    for text in (out["invitation"]["text"], out["reset"]["text"], out["users"]):
        assert "[object" not in text


# --------------------------------------------------------------------------- deployment files

def test_dependencies_are_pinned_and_locked():
    lock = read("requirements.lock").lower()
    for line in read("requirements.txt").splitlines():
        if line and not line.startswith("#"):
            m = re.fullmatch(r"([A-Za-z0-9_.-]+)(\[[a-z,]+\])?==([0-9][\w.]*)", line)
            assert m, f"not pinned: {line}"
            assert f"{m[1].lower()}=={m[3]}" in lock, line
    assert "--hash=sha256:" in lock


def test_container_and_hosting_files():
    dockerfile = read("Dockerfile")
    assert "--require-hashes" in dockerfile and "\nUSER casewright" in dockerfile
    assert "${PORT:-8000}" in dockerfile and "--workers 1" in dockerfile
    compose = yaml.safe_load(read("docker-compose.yml"))
    assert compose["services"]["casewright"]["ports"] == ["127.0.0.1:8000:8000"]
    ignored = read(".dockerignore").split()
    for entry in ("local-docs/", ".worktrees/", "data/", ".env"):
        assert entry in ignored
    render = yaml.safe_load(read("render.yaml"))
    service = render["services"][0]
    assert service["plan"] == "free" and service["healthCheckPath"] == "/health" and "databases" not in render
    env = {e["key"]: e for e in service["envVars"]}
    for secret in ("DATABASE_URL", "CASEWRIGHT_SECRET", "CRON_TOKEN"):
        assert "value" not in env[secret]
    assert env["CASEWRIGHT_TRUSTED_PROXY_HOPS"]["value"] == "1"


def test_env_example_is_safe_to_copy_unchanged():
    values = dict(line.split("=", 1) for line in read(".env.example").splitlines()
                  if line and not line.startswith("#"))
    # These may be commented out or empty, but must never carry a value.
    assert not values.get("CASEWRIGHT_DEMO_MODE")
    assert "ANTHROPIC_API_KEY" not in values and not values.get("SMTP_HOST") and not values.get("RESEND_API_KEY")
    # An empty value replaces the default for these, so they must stay commented out.
    for name in ("CASEWRIGHT_DB", "CASEWRIGHT_UPLOADS", "CASEWRIGHT_SCAN_HOURS", "CASEWRIGHT_MAX_UPLOAD_MB",
                 "SMTP_PORT", "SMTP_FROM", "CASEWRIGHT_MODEL"):
        assert name not in values
