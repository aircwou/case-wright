/* In-app help. Mirrors docs/USER_GUIDE.md and docs/WORKING_PROCEDURE.md in a shorter, friendlier form. */
window.HELP = [
  { id: "quick-start", title: "Quick start (3 minutes)", html: `
    <h2>Quick start</h2>
    <p>Casewright writes complete teaching cases from real-world business stories. You don't need any experience with AI.</p>
    <ol>
      <li><b>Find a story.</b> A news article, report or announcement where a company faces a decision.</li>
      <li><b>Click <a href="#/new">New case</a></b> and give Casewright the link, a file, your voice, or pasted text.</li>
      <li><b>Check the context</b> (industry, function, role, maturity, geography). We fill it in for you; change anything that doesn't fit.</li>
      <li><b>Click Write my case.</b> In 3 to 8 minutes you get the case, exhibits, stakeholder views, a teaching note and a quality check.</li>
      <li><b>Review, edit and share</b> with one link, or download it as a Word file.</li>
    </ol>
    <div class="callout info"><svg class="icon" aria-hidden="true"><use href="/static/shared/icons.svg#i-info"/></svg><div>Prefer to have ideas brought to you? Open <a href="#/monitor">Case ideas</a>, list the industries and topics you teach, and Casewright will email you case-worthy news every 6 hours.</div></div>
    <h2>What you get</h2>
    <ul>
      <li><b>Case narrative</b>: a protagonist, a decision, background and stakes, without giving away the answer.</li>
      <li><b>Exhibits</b>: 3 to 5 numbered tables students can calculate with.</li>
      <li><b>Stakeholder perspectives</b>: who is affected and what they want.</li>
      <li><b>Teaching note</b> (only you see it): session plan, assignment questions, model answers, board plan, rubric.</li>
      <li><b>Quality check</b>: what passed, what to watch, and every illustrative detail the AI added.</li>
    </ul>` },

  { id: "materials", title: "Learning materials", html: `
    <h2>Optional extras for your class</h2>
    <p>Nothing here is made unless you ask. Tick what you want in step 2 of a new case, or make them later from <b>Study materials</b> in the menu (or the <b>Study materials</b> tab inside a case).</p>
    <ul>
      <li><b>Study cards</b>: revision cards with answers to reveal. You can share them with students.</li>
      <li><b>Role-play</b>: roles with private briefs, a timed flow, debrief questions and evaluation criteria.</li>
      <li><b>Classroom materials</b>: activities, debates, a quiz with answers and reflection questions.</li>
      <li><b>Case overview</b>: a one-page summary of the situation, the decision, the key facts and who is involved, with questions to think about before class. It never gives an answer. You can include it in the student link, where it is the first thing students see.</li>
      <li><b>Infographic</b>: key figures, a chart, a timeline, the stakeholders and the options as graphics. Students can choose up to six blocks, open the poster full screen (one page on a laptop, a tall poster on a phone) and print it as a single page. The Word file holds the words only, and the infographic also has a plain-text version under it. Numbers that are not in the case are left out. You can include it in the student link.</li>
    </ul>
    <p>View, print or download each one as a Word file. <b>Regenerate</b> replaces it with a new version. You can remove a single card, quiz question or activity, and <b>Undo last change</b> brings the earlier version back. The case is never changed.</p>
    <p><b>What students see.</b> The student link opens on the overview with a <b>Start the case</b> button and a one-line “first instinct” box. Pages count as finished when the student reaches the end, a short <b>Check your reading</b> step helps them test themselves, and they can set text size and spacing. Everything they write stays in their browser. You can see totals only (how many times the link was opened, which pages, and how many said the case was clear) in the share window. No names, cookies or addresses are stored. Mark the case as <b>reviewed</b> once you have read it, and remember that students see saved changes straight away.</p>
    <div class="callout info"><svg class="icon" aria-hidden="true"><use href="/static/shared/icons.svg#i-info"/></svg><div>These are AI-written drafts. Check them before class.</div></div>` },

  { id: "create", title: "Create a case (Method 1)", html: `
    <h2>Step 1: Choose your source</h2>
    <ul>
      <li><b>Web link</b>: paste the full address of an online article.</li>
      <li><b>Upload a file</b>: PDF, Word (.docx), text, or a voice memo from your phone (mp3, m4a, wav). Up to 25 MB.</li>
      <li><b>Speak</b>: press <b>Start speaking</b> and describe the situation, then <b>Stop</b>. Works in Chrome and Edge.</li>
      <li><b>Type or paste</b>: your notes or the article text, at least a few sentences.</li>
    </ul>
    <div class="callout info"><svg class="icon" aria-hidden="true"><use href="/static/shared/icons.svg#i-info"/></svg><div>A link didn't work? Many news sites block automatic reading. In your browser choose <b>Print → Save as PDF</b> and upload the PDF instead.</div></div>
    <h2>Step 2: Check the context</h2>
    <p>The AI reads your source and suggests the <b>industry, business function, protagonist's role, organisation maturity and geography</b>. Click a box to pick from a list or type your own. You can also choose students, length, whether to disguise the company, the course and the language, and add anything to emphasise in plain words, for example <i>"Make students calculate break-even."</i></p>
    <p>The <b>case potential</b> score tells you how teachable the story is. Under 50 usually means there's no clear decision in the source.</p>
    <h2>Step 3: Write the case</h2>
    <p>Click <b>Write my case</b>. Six stages run: analysing the source, designing the dilemma, writing the narrative, building exhibits and stakeholder views, writing the teaching note, and checking quality. It takes 3 to 8 minutes. You can close the page; we'll tell you in your Inbox when it's ready.</p>` },

  { id: "review", title: "Review and edit", html: `
    <h2>Edit by hand</h2>
    <ol><li>Open the case and click <b>Edit</b>. A bar appears with <b>Save changes</b> and <b>Discard</b>, and the text you can change is outlined.</li><li>Click into any text or table cell and type.</li><li>Click <b>Save changes</b>.</li></ol>
    <h2>Edit by asking the AI</h2>
    <p>Type what you want in the <b>Revise with AI</b> box above the Case, Exhibits, Stakeholders or Teaching note, then press the button. For example:</p>
    <ul><li>"Make the opening more dramatic."</li><li>"Add a 5-year income statement."</li><li>"Convert all figures to US dollars."</li><li>"Make it a 60-minute session with a role-play."</li></ul>
    <h2>Nothing is lost</h2>
    <p>The first draft and the 19 newest versions are kept (fewer if your storage fills up). Click <b>History</b> to see the history and <b>Restore</b> any earlier version.</p>
    <h2>Before you teach</h2>
    <p>Open the <b>Quality check</b> tab. It lists anything that needs attention and <b>every illustrative (invented) detail</b>, such as a made-up quote or a filled-in figure. The <b>Source</b> tab shows each figure with the exact words it came from. Please read the full case yourself before using it in class.</p>` },

  { id: "quiz", title: "Live quiz", html: `
    <h2>A quick question game on phones</h2>
    <p>A live quiz turns a finished case into 5 to 20 questions that your class answers on their phones, with a score for speed and a streak bonus. Open a case, choose <b>Teach this case</b> then <b>Run a live quiz</b>, or find it under <a href="#/quiz">Live quiz</a>.</p>
    <ol>
      <li>Pick how many questions and how long each one lasts. Casewright writes them from the student version of the case (never the teaching note).</li>
      <li><b>Check every question.</b> Edit the text, mark the correct answer, change the time, reorder, add or delete, or rewrite one.</li>
      <li>Click <b>Open lobby</b>. Put the projector screen up and students join with the 6-digit code or the QR code and a nickname.</li>
      <li>Click <b>Start the quiz</b>. Each question closes when time is up or everyone has answered. Then show the answer, the leaderboard and go on. Press <b>N</b> for the big button.</li>
    </ol>
    <p>A correct answer scores 500 to 1000 points, the faster the more. Each correct answer in a row after the first adds 50 points (up to 250). Equal scores share a place. Players never see the correct answer before you do; you can download the results as a CSV file at the end.</p>
    <div class="callout info"><svg class="icon" aria-hidden="true"><use href="/static/shared/icons.svg#i-info"/></svg><div>Quizzes end 6 hours after you open the lobby. Delete one from the Live quiz list to remove its players and answers.</div></div>` },

  { id: "arena", title: "Case Arena (live class game)", html: `
    <h2>A game for every case, for up to 100 students</h2>
    <p>When a case is written, Casewright drafts a game plan for it in the background (your administrator can switch this off; you can always design one from a case). Find it under <a href="#/arena">Case Arena</a>, marked <i>Ready for you to review</i>. Choose <b>Individual</b> play (each student types their own name on their phone) or <b>Teams</b>, and the class size (up to 100).</p>
    <ol><li>Click <b>Review and open</b> (or, on a case, <b>Teach this case</b> → <b>Run in Arena</b> → <b>Design the game</b> for another game).</li>
      <li>Edit rounds, timers and rubrics. Approve every plot twist and market shock, then click <b>Approve and open lobby →</b>.</li>
      <li>Show <b>Open projector view</b>. Students scan the QR code or type the code on their phones; no account needed.</li>
      <li>For each round: <b>Start</b>, <b>Release</b>, <b>Lock submissions</b>, check scores, then <b>Reveal</b>.</li>
      <li><b>End game</b> shows awards and a debrief. Download the Results or Audit CSV.</li></ol>
    <p><b>Scoring:</b> quality (rubric out of 100), speed (up to 5, only for complete answers that pass the quality threshold) and bonus are kept separate. Click <b>Review</b> to change any score; a reason is required and every change is logged.</p>
    <p><b>Rankings:</b> click <b>Rankings</b> in the game, or <b>Rankings</b> on the Case Arena page, to see every student ranked with their score in each round. Search, print or download CSV. Rankings stay after the game ends.</p>
    <p>The projector never shows drafts. In team play it shows team names only; in individual play the student's own name is their player name, and students are told this when they join. If a phone goes offline, its answer is kept and sent when it reconnects.</p>` },

  { id: "share", title: "Share, download and print", html: `
    <h2>Share with students</h2>
    <ol><li>Open the case, choose <b>Teach this case</b>, then <b>Share with students</b>.</li><li>Tick <b>Turn on the student link</b> and click <b>Save</b>.</li><li>Click <b>Copy link</b> and paste it into your LMS, email or messaging group.</li></ol>
    <p>Students don't need an account. They see the case, exhibits and stakeholders, but not the teaching note (unless you tick that box for co-instructors). Study cards are included only if you tick them. Untick the link at any time to stop sharing.</p>
    <h2>Download</h2>
    <p>Choose <b>Teach this case</b> then <b>Export</b> for Word files: the student case, the teaching note, or the full package. Choose <b>Print or save as PDF</b> to print the tab you're looking at.</p>` },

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
    <p>Each idea shows a score, the headline, a possible dilemma and the reason it scored well. Click <b>Write this case</b> to start writing. If the news site blocks reading, Casewright researches the event from other reputable reports. Click <b>Not interested</b> to hide an idea.</p>
    <div class="callout info"><svg class="icon" aria-hidden="true"><use href="/static/shared/icons.svg#i-info"/></svg><div>Getting too many ideas? Edit the watchlist and raise the minimum score. Too few? Add more keywords or lower the score.</div></div>` },

  { id: "procedure", title: "Working procedure (checklist)", html: `
    <h2>Standard working procedure</h2>
    <h3>A. Create</h3><ol><li>Identify an event where an organisation faces a decision.</li><li>New case → choose source → Continue.</li><li>Check context, set length and audience → Write my case.</li><li>Wait 3 to 8 minutes (Inbox tells you when it's ready).</li></ol>
    <h3>B. Review</h3><ol><li>Read the whole case.</li><li>Read the Quality check, especially the illustrative details.</li><li>Spot-check figures on the Source tab and the Exhibits.</li><li>Fix by hand (Edit) or with Revise with AI.</li><li>Adjust the teaching note's session plan to your class length.</li></ol>
    <h3>C. Share</h3><ol><li>Share with students → turn on link → copy into your LMS. Or download the Word file.</li><li>Download the teaching note for yourself.</li><li>Turn off the link after the course.</li></ol>
    <h3>D. Case ideas</h3><ol><li>Create a watchlist → Check now.</li><li>Read emailed digests every 6 hours.</li><li>Write this case → continue with B and C.</li></ol>
    <div class="callout info"><svg class="icon" aria-hidden="true"><use href="/static/shared/icons.svg#i-info"/></svg><div><b>Academic integrity:</b> never present an illustrative (invented) quote or number as a real fact. Keep the label or replace it with verified information.</div></div>` },

  { id: "faq", title: "Questions and problems", html: `
    <details><summary>Is the case accurate?</summary><p>Facts and figures from your source are kept as written, and the Source tab shows where each came from. Details added to make the case teachable are labelled illustrative and listed on the Quality tab. Always read the case before teaching it.</p></details>
    <details><summary>The web link didn't work.</summary><p>The site may block automatic reading or have a paywall. Save the page as PDF and upload it, or copy the text and use Type or paste.</p></details>
    <details><summary>I can't see the Start speaking button.</summary><p>Live dictation works in Chrome and Edge. In other browsers, record a voice memo on your phone and upload it, or type.</p></details>
    <details><summary>My case says "Needs attention".</summary><p>Read the message on the page and click <b>Try again</b>. If it keeps happening, try a longer or clearer source.</p></details>
    <details><summary>Can I keep the real company name?</summary><p>Yes, that's the default. Choose <b>Disguise the company</b> in step 2 for sensitive situations.</p></details>
    <details><summary>Can I write in other languages?</summary><p>Yes. Type the language in step 2.</p></details>
    <details><summary>Who can see my cases?</summary><p>Other users can't, unless you turn on the student link for a case. The people who run the site can access its database, and your material is sent to AI services to be processed. See the <a href="#/privacy">privacy notice</a>.</p></details>
    <details><summary>Can I upload confidential material?</summary><p>No. Don't upload confidential or personal data: it is sent to third-party AI services, which are named on the screen before you send it.</p></details>
    <details><summary>How do I change or reset my password?</summary><p>Change it under <a href="#/settings">Settings</a>. If you forgot it, ask your administrator for a temporary password.</p></details>
    <details><summary>It says I've reached a limit.</summary><p>The site limits how many cases, revisions, source readings and checks can run in 24 hours. The message says which limit and when to try again.</p></details>
    <details><summary>The first page takes a minute to open.</summary><p>Some free hosting puts the site to sleep when nobody is using it. Wait about a minute and it will respond.</p></details>
    <details><summary>I'm not getting emails.</summary><p>Check <a href="#/settings">Settings</a> that email alerts are on, and look in your spam folder. If your institution hasn't set up email yet, all messages still appear in your <a href="#/inbox">Inbox</a>.</p></details>` },

  { id: "admin", title: "For administrators", html: `
    <h2>Switching on real AI generation</h2>
    <ol>
      <li>Create the first administrator with the command line tool (see <code>docs/DEPLOYMENT.md</code>). It shows a two-factor secret for your authenticator app.</li>
      <li>Open the <a href="/admin">admin panel</a> and sign in with your email, password and six-digit code.</li>
      <li>Add an AI provider (for example OpenRouter or Google Gemini), enter its key and model, use <b>Test connection</b>, and put it in the writing order.</li>
      <li>Optional: set a <b>daily request limit</b> so the next provider takes over before one runs out, and give a step (such as writing the case text) its own provider order.</li>
    </ol>
    <p>Changes apply to the next AI call, without a restart. Until a provider is set up, Casewright runs in <b>demo mode</b> with sample content.</p>
    <h2>People</h2>
    <p>In the admin panel you can create invitations, choose who may register, set usage limits, disable accounts, reset passwords and read the audit log.</p>
    <h2>Server settings</h2>
    <p>Database, secret, email and scheduled scans are set with environment variables. Full instructions are in <code>docs/DEPLOYMENT.md</code>. Keep a safe copy of <code>CASEWRIGHT_SECRET</code>: without it, stored AI keys can't be read.</p>` },
];

/* Privacy notice, public at #/privacy. Whoever runs a site should adapt it to their institution. */
window.PRIVACY = `
  <h1>Privacy notice</h1>
  <p>This describes what the Casewright software does with information. The person or institution running this site is responsible for it; ask them about their own policies or to have your data removed.</p>
  <h2>What is stored</h2>
  <ul>
    <li>Your name, institution, email address and a one-way hash of your password.</li>
    <li>The source text you provide, your cases and earlier versions, watchlists, case ideas and inbox messages.</li>
    <li>Usage records (such as how many cases were written and which AI service was used) and a log of administrator actions, which includes network addresses.</li>
    <li>A sign-in cookie. There are no advertising or tracking cookies.</li>
    <li>On student pages, the reader's progress, known study cards and decision notes are kept in their own browser and never sent to the server.</li>
  </ul>
  <p>Uploaded files are used to extract text. Deleting a case removes it and its versions from the live database; backups made by the host may keep copies for a while.</p>
  <h2>Who receives information</h2>
  <ul>
    <li><b>AI services</b> receive your source material, instructions and watched news items so they can write and score cases. Their own terms apply, and some free services may keep the material, let people review it or use it to improve their products. Do not submit confidential or personal data.</li>
    <li><b>Google's unpaid Gemini API</b>: Google's terms say not to submit sensitive, confidential or personal information, and allow only paid services in apps offered to users in the European Economic Area, Switzerland or the United Kingdom.</li>
    <li><b>News and web sites</b>: links you give are fetched by the server, and watchlist words are sent to news search (Google News) and the feeds you add.</li>
    <li><b>Email, hosting and database providers</b> chosen by whoever runs the site process the data needed to provide the service.</li>
    <li><b>Your browser's speech service</b> may receive audio if you use live dictation.</li>
    <li><b>Anyone with a student link</b> can read that case (and its teaching note, if you included it) until you turn the link off.</li>
  </ul>`;
