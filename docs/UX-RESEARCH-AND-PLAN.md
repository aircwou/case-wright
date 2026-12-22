# Casewright UI/UX/CX research and resolving plan

Written 2026-12-22 from four parallel reviews: a benchmark of comparable platforms, a code audit of the student side, a code audit of the professor side, and a learning-science review. The audits read the code and did not run a browser, except where marked. Web findings come from search summaries, not full papers, and unverified items are marked.

## 1. The headline

1. **A summary page cannot stop students pasting the case into a chatbot.** Nothing found prevents it, and nothing found shows that detection works. What reduces the incentive is making the student's own thinking part of the page: commit to a position first, answer a few low-stakes questions, and bring that thinking to class.
2. **The biggest evidence-backed risk is unguarded AI use.** In a field experiment with about 1,000 students (reported by Wharton, PNAS), a plain chatbot lowered later unassisted exam scores by 17%. A version that made students attempt problems first matched the control group.
3. **The student journey has no clear start and "progress" means "tab opened".** Clicking through every tab shows 100% without reading anything.
4. **Professors have no safe path from "review" to "share".** Edits go live to students immediately, and nothing shows that a case is shared.

## 2. Problems in what was built this session (fix first)

| # | Problem | Where |
|---|---|---|
| P0 | Overview number tiles use near-white text on pale tiles in dark theme (about 1.1:1 contrast) | `.snap-fig` in case.css |
| P0 | The poster's coloured headers can print as white text on white, because print-colour is only set on the wrapper (verify in a print preview) | `.ig-head`, `.ig-panel h3`, `.ig-foot` |
| P1 | Full-screen poster is not a real dialog: no role, no focus trap, page behind stays reachable by Tab | materials.js `full()` (`behindModal()` already exists in core.js) |
| P1 | Poster "stage" mode turns on for a phone in landscape and shrinks text to about 5px | `fit()` in materials.js |
| P1 | "On this page" links scroll under the sticky bar on wide screens | `scroll-margin-top` / `--sticky-off` |
| P1 | Every student page change announces the case title, never the page name | main.js route handler |
| P2 | Reading line length is 92ch; the token says 70ch | `.s-doc :is(p, ul, ol)` |
| P2 | Help text said "up to four blocks" (poster allows six). Fixed in this change | help.js |

## 3. The plan

Effort: S = under a day, M = a few days, L = a week or more.

### Phase 0: repair this session's work (S)
Fix every row in section 2. Add dark-theme and print checks to the QA script.

### Phase 1: the student journey (the answer to the chatbot problem)
1. **Start button and honest time estimate** on Overview ("Start the case, about 8 min"). Collapse the legal disclaimer. (S)
2. **Commit before reveal.** A one-line position or confidence rating before the decision page, skippable and saved only in the browser. (S)
3. **Progress that means something.** A page counts as done after the student reaches its end or answers something. Show "Next: Exhibits". (S)
4. **Retrieval check after reading:** 3 to 5 questions with feedback, using the existing quiz engine. It must stay formative: a Brookings review of flipped classes links graded pre-class quizzes to smaller gains. (M)
5. **Confidence calibration after the decision.** (S)
6. **Slimmer sticky chrome on phones.** The top bar plus bottom pager can take about 22% of a portrait phone and over 45% in landscape. (S)
7. **Completion state** ("You've read the case: draft your decision or try the cards") and a "cards I don't know yet" filter. (S)
8. **Reading comfort options:** text size and spacing. Evidence says spacing matters more than a special dyslexia font. (S)

### Phase 2: professor trust and review
1. **"Shared with students" badge** on the case header, case rows and each material. (S)
2. **Quality score and failed checks inside the share dialog**, with a warning (not a block). (S)
3. **"Live link" warning** on Edit and Revise while sharing is on. (S)
4. **Revision diff with Undo**, and a History compare view. (M)
5. **Provenance shown inline** (illustrative and unsupported spans), not only on the Quality tab. (M)
6. **Edit or delete single quiz questions and cards**, with one-click undo of a regenerate. (M)
7. **Stronger AI-draft banner** until the professor marks the case "Reviewed". (S)

### Phase 3: live class and customer experience
1. **Host console buttons show a busy state.** On a slow server, Start round and Lock look dead. (S)
2. **Projector retries a failed first load** every few seconds, and has a "Present full screen" button. (S)
3. **Emailed password reset.** Today recovery needs an administrator. (M)
4. **Sample case and "try an example article"** so a new professor can try Edit, Share and Arena without waiting 3 to 8 minutes. (M)
5. **Longer onboarding checklist** (review, share, run a class) and **course templates / remembered defaults.** (M)
6. **Lifecycle emails:** welcome, "case ready", a 3-day "not shared yet" nudge. (M)
7. **Privacy-safe signals for professors**, aggregate only: link opens per day, which tabs were opened, an optional "Was this clear?" thumb, and "N% committed a position before class". No per-student tracking. (M)
8. **Data export and deletion** in Settings. (M)

### Phase 4: performance and accessibility hardening
- A separate student entry page: students currently load about 10 CSS files and roughly 400KB of JS including arena and quiz code. (M)
- Preload the case body font, reserve space for the poster, skeleton screens for page loads. (S)
- ARIA names and a roving tab index for edit mode. Flashcard live-region fixes. Quiz timers: extend or off. (M)
- One shared error translator. Some words are matched loosely, so "failed to generate" can be reported as "the AI service was too busy". (S)

### Deferred
Annotation and highlighting on the case text, spaced-repetition reminders, personalised case variants. Little or no direct evidence, and high effort.

## 4. Things the research says to avoid
- Streaks or loss-aversion that reward doing the minimum.
- Graded pre-class gates.
- Presenting source lists as proof of accuracy: citations raise trust even when wrong (Nielsen Norman Group).
- Full-width text lines on large screens: keep the text column narrow and let visuals go wide.
- Per-student surveillance of any kind.

## 5. Evidence quality
- The platform benchmark searched summaries only. It found nothing usable on Harvard Business Publishing's or Ivey's reading interface, Coursera/edX, or Notion/Medium, so those are unverified. The Kahoot, Mentimeter and Quizlet patterns are sourced.
- The learning-science sources are real but partly secondary (a Wharton write-up of a PNAS study, search summaries of meta-analyses). "Commit before reveal" is reasoned from the retrieval and guardrail evidence; no study of that exact pattern was found.
- The code audits are static reads. The dark-mode and print findings come from reading the CSS and need a browser check.
