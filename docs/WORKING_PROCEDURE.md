# Casewright Working Procedure

A step-by-step standard operating procedure (SOP) for faculty and for the people who run Casewright.
Use it as a printed checklist the first few times.

---

## Procedure A: Write a case from a source you found (Method 1)

**Time needed:** about 15 minutes of your time, plus 3 to 8 minutes of waiting.

| # | Action | Where | Done when |
|---|---|---|---|
| A1 | Identify a real-world event: a newspaper article, magazine report, industry announcement or company development where an organisation faces a decision | Outside Casewright | You can say in one sentence what decision a manager faces |
| A2 | Sign in to Casewright | Browser | You see the Home page |
| A3 | Click **New case** | Top menu | Step 1 screen appears |
| A4 | Choose the source type: **Web link**, **Upload a file** (PDF/DOCX/TXT/audio), **Speak**, or **Type or paste** | Step 1 | The tile is highlighted blue |
| A5 | Provide the source (paste link, choose file, dictate, or paste text) and click **Continue** | Step 1 | Step 2 screen shows a summary of your source |
| A6 | If you get a "couldn't read" message: save the article as PDF and upload it, or paste the text | Step 1 | Step 2 appears |
| A7 | Read the summary and the case-potential score. Scores under 50 usually mean the story lacks a clear decision; consider a richer source | Step 2 | You're satisfied the story is teachable |
| A8 | Check and correct the context: industry, function, protagonist role, maturity, geography | Step 2 | Fields match your course |
| A9 | Choose students, case length, company names (real or disguised), course and language. Add any emphasis in plain words | Step 2 | All set |
| A10 | Click **Write my case** | Step 2 | Progress screen appears |
| A11 | Wait 3 to 8 minutes, or close the page and wait for the Inbox/email message | Progress screen | Case opens on the **Case** tab |
| A12 | If the case shows **Needs attention**, read the message and click **Try again**, or start again with a different source | Case page | Case is ready |

## Procedure B: Review, edit and approve the case

| # | Action | Where | Done when |
|---|---|---|---|
| B1 | Read the **Case** tab from start to finish. Check the protagonist, the decision and that the case doesn't give away the answer | Case tab | Read fully |
| B2 | Open the **Quality check** tab. Read every item marked **!**, and the list of **illustrative (invented) details** | Quality tab | You know what was invented |
| B3 | Open the **Source** tab and spot-check key figures against the source wording | Source tab | Figures verified |
| B4 | Open **Exhibits**. Check that the numbers make sense and that totals add up | Exhibits tab | Exhibits verified |
| B5 | Make small fixes by hand: **Edit**, change text, **Save changes** | Any tab | Saved message shown |
| B6 | Make bigger changes with **Revise with AI**: type an instruction and press the button | Case, Exhibits, Stakeholders, Teaching note | Revised content shown |
| B7 | Read the **Teaching note**. Adjust the session plan to your class length and add your own questions | Teaching note tab | Plan fits your session |
| B8 | If a revision went wrong, use **History → Restore** to return to an earlier version | History | Earlier version back |
| B9 | Approve: you're comfortable teaching the case as it stands | | Case approved |

**Data rule:** never upload confidential or personal data; sources are sent to third-party AI services.

**Academic integrity rule:** never present an illustrative detail (an invented quote or number) as a real fact. Keep the labels, or replace them with verified information.

## Procedure C: Share and distribute

| # | Action | Where | Done when |
|---|---|---|---|
| C1 | Click **Share with students**, tick **Turn on the student link**, click **Save** | Case page | A link appears |
| C2 | Leave **Also include the teaching note** unticked for students | Share dialog | |
| C3 | Click **Copy link** and post it in your LMS, email or messaging group | Share dialog | Students have the link |
| C4 | Alternatively, **Download → Student case + exhibits (Word)** and upload the file to your LMS | Download dialog | File distributed |
| C5 | Download **Teaching note only** for your own preparation | Download dialog | Saved on your computer |
| C6 | After the course, turn the link off: untick **Turn on the student link**, click **Save** | Share dialog | Link no longer works |

## Procedure C2: Run a Case Arena session (optional)

| # | Action | Where | Done when |
|---|---|---|---|
| G1 | Open **Case Arena** and click **Review and open** on the game drafted with the case (or, on the case page, **🏆 Case Arena game** → **✨ Design the game** for another one) | Case Arena page | Game plan appears |
| G1a | Choose *How students play* (individual or teams) and the class size (up to 100) | Game plan → Players and settings | Settings saved |
| G2 | Edit rounds, timers and rubrics; approve every twist and shock; save | Game-plan editor | *Before teams can join* is empty |
| G3 | Click **Approve and open lobby →**; open the projector view on the classroom screen | Arena console | Code and QR code visible |
| G4 | Teams join by QR code or code; check every team appears | Projector / console | *Teams (n/n)* matches the room |
| G5 | For each round: **Start** → **Release** → **Lock submissions** → review scores → **Reveal** | Arena console | Round revealed |
| G6 | Override any score you disagree with (reason required) | Review dialog | Override shown as *instructor* |
| G7 | **🏁 End game**; run the debrief; download Results CSV and Audit CSV | Arena console | CSVs saved |
| G8 | Open **🏅 Rankings** to review every student's scores; print or download if needed | Rankings page | Rankings recorded |

**Large classes.** One game holds up to 100 students. A server with 2 CPU cores comfortably runs one class of 100;
run one class per server process (see the deployment guide). With real AI scoring, 100 answers are scored about eight
at a time, so expect one to two minutes before every score in a round is ready; use that time for discussion.

**Rehearsal with 10 teams (recommended before first class use).** Run the server in demo mode
(`CASEWRIGHT_DEMO_MODE=1`), open the console on a laptop, the projector view in a second window and ten phone or
browser windows (private windows count as separate teams). Check that all ten teams join, see the same instructions,
submit at about the same time, and that one window taken offline while submitting delivers its answer when it comes
back. Then lock, reveal, override one score, run a plot twist, end the game and download the CSV.

## Procedure D: Let Casewright find cases for you (Method 2)

| # | Action | Where | Done when |
|---|---|---|---|
| D1 | Click **Case ideas → + New watchlist** | Case ideas | Watchlist form open |
| D2 | Enter a name, industries, keywords or company names, and optional regions | Form | |
| D3 | Set the minimum score (start at 60) and keep **Active** ticked. Click **Save** | Form | Watchlist listed |
| D4 | Click **Check now** to get the first ideas immediately | Watchlist | Ideas listed below |
| D5 | From then on, Casewright scans every 6 hours and emails you a digest of new ideas | Automatic | Email/Inbox message received |
| D6 | Open **Case ideas**. Read the headline, score, possible dilemma and rationale. Click the headline to read the original | Case ideas | |
| D7 | Click **Draft as case** on a promising idea | Case ideas | Progress screen appears |
| D8 | Continue with Procedure B (review) and Procedure C (share) | | |
| D9 | Click **Not interested** on ideas you don't want, to keep the list clean | Case ideas | |
| D10 | Too many or too few ideas? **Edit** the watchlist: raise or lower the minimum score, or change keywords | Watchlist | |

## Procedure E: Running the service (administrators)

| # | Action | Frequency |
|---|---|---|
| E1 | Install following `DEPLOYMENT.md`; set `CASEWRIGHT_SECRET` (keep a copy) and `CASEWRIGHT_BASE_URL`; create the first administrator; add AI providers in `/admin`; invite users | Once |
| E2 | Set up email (Resend API or SMTP); test by writing a case and checking the "case ready" email. On hosting that sleeps, also set up the external scan scheduler | Once |
| E3 | Put the app behind HTTPS (a reverse proxy such as Caddy or Nginx, or a cloud platform) | Once |
| E4 | Back up the database (`DEPLOYMENT.md` section 8) and test a restore now and then | Daily |
| E5 | Check `/health` returns `{"ok": true}`, and look at the server log for `Event Monitor scheduled` | Weekly |
| E6 | Review usage, errors and the audit log in `/admin`; check provider limits, terms and any costs | Monthly |
| E7 | Update: back up, then follow `DEPLOYMENT.md` section 8. The database upgrades itself | As needed |

## Roles and responsibilities

| Role | Responsible for |
|---|---|
| Professor | Choosing sources, checking context, reviewing every case before teaching (Procedure B), sharing |
| Programme office / TA (optional) | Formatting Word exports in the institution's template, uploading to the LMS |
| IT administrator | Installation, providers and keys, users, email, HTTPS, backups, updates (Procedure E) |
