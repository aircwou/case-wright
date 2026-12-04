/* In-app help. Mirrors docs/USER_GUIDE.md and docs/WORKING_PROCEDURE.md in a shorter, friendlier form. */
window.HELP = [
  { id: "quick-start", title: "Quick start (3 minutes)", html: `
    <h2>Quick start</h2>
    <p>Casewright writes complete teaching cases from real-world business stories. You don't need any experience with AI.</p>
    <ol>
      <li><b>Find a story.</b> A news article, report or announcement where a company faces a decision.</li>
      <li><b>Click <a href="#/new">New case</a></b> and give Casewright the link, a file, your voice, or pasted text.</li>
      <li><b>Check the context</b> (industry, function, role, maturity, geography). We fill it in for you; change anything that doesn't fit.</li>
      <li><b>Click ✨ Write my case.</b> In 3 to 8 minutes you get the case, exhibits, stakeholder views, a teaching note and a quality check.</li>
      <li><b>Review, edit and share</b> with one link, or download it as a Word file.</li>
    </ol>
    <div class="tip">Prefer to have ideas brought to you? Open <a href="#/monitor">Case ideas</a>, list the industries and topics you teach, and Casewright will email you case-worthy news every 6 hours.</div>
    <h2>What you get</h2>
    <ul>
      <li><b>Case narrative</b>: a protagonist, a decision, background and stakes, without giving away the answer.</li>
      <li><b>Exhibits</b>: 3 to 5 numbered tables students can calculate with.</li>
      <li><b>Stakeholder perspectives</b>: who is affected and what they want.</li>
      <li><b>Teaching note</b> (only you see it): session plan, assignment questions, model answers, board plan, rubric.</li>
      <li><b>Quality check</b>: what passed, what to watch, and every illustrative detail the AI added.</li>
    </ul>` },

  { id: "create", title: "Create a case (Method 1)", html: `
    <h2>Step 1: Choose your source</h2>
    <ul>
      <li><b>🔗 Web link</b>: paste the full address of an online article.</li>
      <li><b>📄 Upload a file</b>: PDF, Word (.docx), text, or a voice memo from your phone (mp3, m4a, wav). Up to 25 MB.</li>
      <li><b>🎤 Speak</b>: press the microphone and describe the situation. Press again to stop. Works in Chrome and Edge.</li>
      <li><b>⌨️ Type or paste</b>: your notes or the article text, at least a few sentences.</li>
    </ul>
    <div class="tip">A link didn't work? Many news sites block automatic reading. In your browser choose <b>Print → Save as PDF</b> and upload the PDF instead.</div>
    <h2>Step 2: Check the context</h2>
    <p>We read your source and suggest the <b>industry, business function, protagonist's role, organisation maturity and geography</b>. Click a box to pick from a list or type your own. You can also choose students, length, whether to disguise the company, the course and the language, and add anything to emphasise in plain words, for example <i>"Make students calculate break-even."</i></p>
    <p>The <b>case potential</b> score tells you how teachable the story is. Under 50 usually means there's no clear decision in the source.</p>
    <h2>Step 3: Write the case</h2>
    <p>Click <b>✨ Write my case</b>. Six stages run: analysing the source, designing the dilemma, writing the narrative, building exhibits and stakeholder views, writing the teaching note, and checking quality. It takes 3 to 8 minutes. You can close the page; we'll tell you in your Inbox when it's ready.</p>` },

  { id: "review", title: "Review and edit", html: `
    <h2>Edit by hand</h2>
    <ol><li>Open the case and click <b>✏️ Edit</b>. Editable text turns light yellow.</li><li>Click into any text or table cell and type.</li><li>Click <b>Save changes</b>.</li></ol>
    <h2>Edit by asking the AI</h2>
    <p>Type what you want in the <b>✨ Improve with AI</b> box above the Case, Exhibits, Stakeholders or Teaching note, then press the button. For example:</p>
    <ul><li>"Make the opening more dramatic."</li><li>"Add a 5-year income statement."</li><li>"Convert all figures to US dollars."</li><li>"Make it a 60-minute session with a role-play."</li></ul>
    <h2>Nothing is lost</h2>
    <p>Every save and AI revision is kept. Click <b>⋯</b> to see the history and <b>Restore</b> any earlier version.</p>
    <h2>Before you teach</h2>
    <p>Open the <b>Quality check</b> tab. It lists anything that needs attention and <b>every illustrative (invented) detail</b>, such as a made-up quote or a filled-in figure. The <b>Source</b> tab shows each figure with the exact words it came from. Please read the full case yourself before using it in class.</p>` },

  { id: "share", title: "Share, download and print", html: `
    <h2>Share with students</h2>
    <ol><li>Click <b>🔗 Share with students</b>.</li><li>Tick <b>Turn on the student link</b> and click <b>Update</b>.</li><li>Click <b>Copy link</b> and paste it into your LMS, email or messaging group.</li></ol>
    <p>Students don't need an account. They see the case, exhibits and stakeholders, but not the teaching note (unless you tick that box for co-instructors). Untick the link at any time to stop sharing.</p>
    <h2>Download</h2>
    <p>Click <b>⬇️ Download</b> for Word files: the student case, the teaching note, or the full package. Choose <b>Print or save as PDF</b> to print the tab you're looking at.</p>` },

  { id: "ideas", title: "Case ideas (Method 2)", html: `
    <h2>Let Casewright find stories for you</h2>
    <ol>
      <li>Open <a href="#/monitor">Case ideas</a> and click <b>+ New watchlist</b>.</li>
      <li>Enter industries (e.g. <i>Retail, Fintech</i>), keywords or company names (e.g. <i>customer loyalty, acquisition</i>) and optionally a country.</li>
      <li>Choose a minimum score (60 is a good start) and click <b>Save</b>.</li>
      <li>Click <b>Check now</b> to see ideas immediately.</li>
    </ol>
    <p>After that, Casewright checks the news <b>every 6 hours</b>, scores each new story for case-worthiness, and sends you an email and an Inbox message with the best ones.</p>
    <h2>Turning an idea into a case</h2>
    <p>Each idea shows a score, the headline, a possible dilemma and the reason it scored well. Click <b>✨ Draft as case</b> to start writing. If the news site blocks reading, Casewright researches the event from other reputable reports. Click <b>Not interested</b> to hide an idea.</p>
    <div class="tip">Getting too many ideas? Edit the watchlist and raise the minimum score. Too few? Add more keywords or lower the score.</div>` },

  { id: "procedure", title: "Working procedure (checklist)", html: `
    <h2>Standard working procedure</h2>
    <h3>A. Create</h3><ol><li>Identify an event where an organisation faces a decision.</li><li>New case → choose source → Continue.</li><li>Check context, set length and audience → Write my case.</li><li>Wait 3 to 8 minutes (Inbox tells you when it's ready).</li></ol>
    <h3>B. Review</h3><ol><li>Read the whole case.</li><li>Read the Quality check, especially the illustrative details.</li><li>Spot-check figures on the Source tab and the Exhibits.</li><li>Fix by hand (Edit) or with ✨ Improve with AI.</li><li>Adjust the teaching note's session plan to your class length.</li></ol>
    <h3>C. Share</h3><ol><li>Share with students → turn on link → copy into your LMS. Or download the Word file.</li><li>Download the teaching note for yourself.</li><li>Turn off the link after the course.</li></ol>
    <h3>D. Case ideas</h3><ol><li>Create a watchlist → Check now.</li><li>Read emailed digests every 6 hours.</li><li>Draft as case → continue with B and C.</li></ol>
    <div class="tip"><b>Academic integrity:</b> never present an illustrative (invented) quote or number as a real fact. Keep the label or replace it with verified information.</div>` },

  { id: "faq", title: "Questions and problems", html: `
    <details><summary>Is the case accurate?</summary><p>Facts and figures from your source are kept as written, and the Source tab shows where each came from. Details added to make the case teachable are labelled illustrative and listed on the Quality tab. Always read the case before teaching it.</p></details>
    <details><summary>The web link didn't work.</summary><p>The site may block automatic reading or have a paywall. Save the page as PDF and upload it, or copy the text and use Type or paste.</p></details>
    <details><summary>I can't see the microphone button.</summary><p>Live dictation works in Chrome and Edge. In other browsers, record a voice memo on your phone and upload it, or type.</p></details>
    <details><summary>My case says "Needs attention".</summary><p>Read the message on the page and click <b>Try again</b>. If it keeps happening, try a longer or clearer source.</p></details>
    <details><summary>Can I keep the real company name?</summary><p>Yes, that's the default. Choose <b>Disguise the company</b> in step 2 for sensitive situations.</p></details>
    <details><summary>Can I write in other languages?</summary><p>Yes. Type the language in step 2.</p></details>
    <details><summary>Who can see my cases?</summary><p>Only you, unless you turn on the student link for a case.</p></details>
    <details><summary>I'm not getting emails.</summary><p>Check <a href="#/settings">Settings</a> that email alerts are on, and look in your spam folder. If your institution hasn't set up email yet, all messages still appear in your <a href="#/inbox">Inbox</a>.</p></details>` },

  { id: "admin", title: "For administrators", html: `
    <h2>Switching on real AI generation</h2>
    <p>Casewright uses Anthropic's Claude models. Put your API key in the server's <code>.env</code> file and restart:</p>
    <pre>ANTHROPIC_API_KEY=sk-ant-...
CASEWRIGHT_MODEL=claude-opus-5-5</pre>
    <p>Without a key, Casewright runs in <b>demo mode</b> with sample content, which is useful for training.</p>
    <h2>Email alerts</h2>
    <pre>SMTP_HOST=smtp.yourdomain.edu
SMTP_PORT=587
SMTP_USER=casewright@yourdomain.edu
SMTP_PASSWORD=...
SMTP_FROM=Casewright &lt;casewright@yourdomain.edu&gt;</pre>
    <h2>Other settings</h2>
    <ul><li><code>CASEWRIGHT_BASE_URL</code>: the public address, used in emails and share links.</li><li><code>CASEWRIGHT_SCAN_HOURS</code>: how often case ideas are checked (default 6).</li><li><code>CASEWRIGHT_SECRET</code>: a long random string.</li></ul>
    <p>Full instructions are in <code>docs/DEPLOYMENT.md</code>.</p>` },
];
