# Casewright UI/UX redesign plan

Status: proposal, nothing implemented yet. Written 2026-12-15 after reviewing `frontend/` (index.html, admin.html, styles.css, arena.css, admin.css, theme.js, and the route/view structure of app.js, arena.js, admin.js).

Goal: one coherent, production-grade interface across the teacher app, the student/shared view, Case Arena (host, projector, team phone) and Admin. Presentation and information architecture change; backend, API, auth and data do not.

---

## 1. What the platform is today

| Surface | Files | Users | Device |
|---|---|---|---|
| Teacher app (home, new case wizard, my cases, case view, study materials, case ideas, inbox, settings, help) | index.html, app.js (1092 lines), styles.css, materials.js, help.js | Faculty | Laptop first, phone second |
| Shared student view (`#/s/:token`) | app.js `viewShared`, `.student`, `.s-nav` | Students, no account | Phone and laptop |
| Case Arena: setup, host console, rankings | arena.js (922 lines), arena.css | Faculty, live in class | Laptop |
| Case Arena: projector screen (`body.arena-screen`) | arena.js, arena.css | Whole classroom | Projector, read from 5-10 m |
| Case Arena: team play (`#/play`) | arena.js, arena.css | Students | Phone, one-handed, in a lesson |
| Admin | admin.html, admin.js, admin.css | 1-2 administrators | Laptop |

Stack facts that shape the plan: no build step, vanilla JS, hash router, views are template literals assigned to `innerHTML` (72 sites), CSS is served as plain files, a strict-CSP test exists (`tests/test_frontend.py`), fonts are self-hosted.

## 2. Audit: what is wrong, and why it matters

Ranked by user impact, not by effort.

### A. Information architecture and navigation (high)
1. Eight top-level items plus Admin in one flat list (Home, New case, My cases, Study materials, Case Arena, Case ideas, Inbox, Help). They are different kinds of thing: a task (New case), a library (My cases, Study materials), a classroom activity (Case Arena), a feed (Case ideas, Inbox), and support (Help). Hick's law: the user must scan all of them every time.
2. Study materials (stored per case in `case_materials`, chosen when a case is created) and Case Arena (route `#/case/:id/arena`) are *derived from a case*, yet they are top-level peers of cases. A teacher cannot tell where to start a class game.
3. "Case ideas" (watchlists plus scanned news events, route `#/monitor`) and "Inbox" (system notifications: case ready, new ideas found, also emailed) are different things that happen to be adjacent. Inbox reads like a mailbox for a platform with no messaging; it is better as a notification bell than a primary destination.
4. Mobile navigation is a hack: a second `.tabbar` that copies state from the main nav through a `MutationObserver` (theme.js), a floating round menu button, and `.tabbar a:nth-child(3){grid-column:4}` to leave a gap for it. Four tabs, one of which is "Inbox", while Arena and Study materials are only reachable through the hidden menu.
5. Sign out sits in the primary nav on mobile; Settings is a link in the username.
6. No breadcrumb or persistent "where am I" on case sub-pages (case, arena setup, host console are three levels deep).

### B. Visual language (high)
1. **Primary and danger are the same colour family.** Primary is `#d1304f`, destructive is `#a61b29`, the record button and the "late" timer are red, the unread badge is red. Pressing a primary button and pressing a destructive one look alike, and red carries no warning value. This is the single most important colour problem.
2. Decoration is doing the work hierarchy should do: four stacked radial gradients on the body, a gradient sidebar, `backdrop-filter: blur(20px)` on every card, pill buttons that scale to 1.04 on hover (shifts layout), a floating raised menu. The look is ornamental rather than functional and it competes with the content (long teaching cases).
3. Cards are the answer to everything. Cards inside cards inside details; the code already patches this with `.card details, .doc details, details details` overrides. There is no layout vocabulary besides "card".
4. Arena CSS is a second design language: 33 lines containing raw hex colours (`#fff7ed`, `#ea580c`, `#eef0f4`, `#475569`, `#fde047`, `#fb923c`, `#f87171`), `rem` where the rest uses `px`, 6/8/10/12px radii that are not tokens, its own chip, table and button variants. styles.css has about 50 more such lines outside its `:root` token block; tokens exist but are not the only source.
5. Unicode characters used as icons: `☰`, `✓`, `↕ ↑ ↓`, emoji glyphs for team avatars. Rendering varies by device and none can be themed or labelled. (An unused `.defs` sprite class exists, so an SVG sprite was intended.)
6. Undefined/orphaned classes: `.btn.big` is used on Home and Arena but has no base rule outside arena.css. Verify and consolidate during component work.

### C. Typography and reading (medium-high)
1. One family (Poppins) for everything. Poppins is wide and geometric: good for headings, tiring for 3-5 page teaching cases and exhibits tables. The case document is the product's core output and has the worst reading typography on the site (17px italic subtitle, 1.7 line height is fine, but the face is wrong for long text).
2. Type scale is ad hoc (28/32/36 h1, 20, 18, 15, 14, 13, 12, plus `.8rem`, `.88rem`, `.9rem` in Arena). No tabular figures except in Arena timers; tables of exhibits and scores should use them.
3. Text at 12-13px carries meaning (chips, pills, table headers, hints).

### D. Accessibility (high, because this is a university product)
Good already: skip link, `:focus-visible` ring, `prefers-reduced-motion`, 44px targets on coarse pointers, `aria-sort`, `role="dialog"`, 16px inputs on mobile.
Gaps:
1. Brand link/primary text colour `#d1304f` on the tinted page is borderline for 4.5:1 and fails on the pink gradient regions. Measure; do not assume.
2. Live regions: only a toast `role=status`. Case generation progress, Arena timer, round changes, score updates and inline validation are not announced.
3. Modal is a div with `role=dialog` (focus trap and return depend on custom code); admin already uses native `<dialog>`. Use one pattern.
4. No error summary or `aria-describedby` wiring on forms; no dark/high-contrast option; projector view relies on colour (yellow/orange/red clock) with no non-colour cue.
5. Drag-and-drop file upload, voice recording and Arena controls need documented keyboard and non-pointer paths.
6. `prefers-color-scheme` is not honoured. Teachers prepare cases in the evening; the projector view is already dark, so the app will have two themes anyway.

### E. Flows and feedback (medium-high)
1. Case generation is the product's long wait (AI, can take minutes, server may be cold). Current feedback: percentage pill plus a stage list. The backend already sends an Inbox message and an email when a case is ready (`jobs.py` calls `mailer.notify`), so leaving is safe, but I did not find the UI telling the user so (verify in `viewCase` while building). Needs: that reassurance, an expected duration, and a failure state with a specific recovery.
2. Wizard is three steps; `app.js` uses localStorage only for student reading progress, so I found no wizard draft saving (verify when building). Inline validation and back-state preservation also need checking in `viewNew`.
3. Home offers two equal marketing-style cards and a list. It does not answer "what do I do now?": continue the case being written, run the game scheduled today, review the new ideas.
4. Destructive actions use `confirm()` (the native browser dialog) in places (`discardEdits`, watchlist delete). Replace with the shared dialog and, for deletes, undo.
5. Empty states exist but are plain text plus a button; first-run has no orientation.

### F. Performance and structure (medium)
1. All five scripts load on every page, including 93 KB arena.js for teachers who never open Arena. Admin loads styles.css fully, then overrides.
2. Backdrop blur on every card is costly on mid-range phones (the CSS already disables it below 1024px, which means the mobile and desktop designs are visibly different).
3. Boot screen and "server waking" message are good; keep.

## 3. Design principles

Source: Figma, "UI design best practices: 7 principles + how to apply them" (https://www.figma.com/resource-library/ui-design-principles/). The seven principles below follow the article's order and names; the last rows are additions from the article's best-practice list and from this product's needs.

| # | Principle (Figma) | What it means for Casewright |
|---|---|---|
| 1 | Hierarchy | Size, weight, contrast and spacing signal what matters. One primary action per screen; title, then next step, then content. The case document gets reading typography; chrome recedes. |
| 2 | Progressive disclosure | Show only the next step, and show where the user is and how many steps remain (wizard stepper, Arena setup). Advanced settings (models, rubric weights, RSS feeds) behind "Advanced". |
| 3 | Consistency | One button, field, card, dialog and status badge, reused by the teacher app, student view, Arena and Admin. Deviations need a reason. |
| 4 | Contrast | Use contrast to direct attention. The article's example (red delete versus grey keep) is exactly our problem: brand crimson and danger red are too close today. |
| 5 | Accessibility | WCAG 2.2 AA as a release gate: colour/luminance contrast, alt text, keyboard navigation, assistive-tech support, 24x24 CSS px minimum targets (we target 44 px). |
| 6 | Proximity | Related controls sit together; dangerous ones (end game, delete) are kept apart from routine ones, as in the article's "quit" example. |
| 7 | Alignment | A strong grid and consistent padding and gaps: 12-column app grid, 720 px reading column, 1120 px content column. |
| + | Article best practices (added here) | Responsive for every screen size; show what is happening (feedback, loading, clear errors); familiar patterns; clear UI copy; shortcuts for common tasks; test with real users. |
| + | Product additions (not from the article) | Colour never carries meaning alone; live-class legibility (projector, phone one-handed); calm, content-first surfaces. |

Direction (recommended, see decisions D1 and D6): **"Calm academic workspace."** Light, quiet surfaces; the crimson brand is kept but used sparingly for primary actions and active state; the case document is the hero; a dark mode that is also the Arena stage theme.

Style generator note: the `ui-ux-pro-max` design-system search for "education classroom AI case study" returned a purple, candy-rounded, landing-page-with-testimonials system (Nunito/DM Sans, "Hero + Testimonials + CTA"). That is a marketing-page pattern and a children's-education typeface mood, so I rejected it for an application used by university faculty. I used the skill's rule priorities (accessibility, touch, layout, type/colour, forms, navigation) instead.

## 4. Foundations (design tokens)

**Proposed, not settled.** The current look follows `docs/AIRC-THEME-PROMPT.md` (rule 6: one system, replace old styles; rule 7: do not invent a new colour or radius), which you chose two commits ago. Several items below deviate from it. They are collected in the deviation list under D6 and need your approval before phase 1.

Three layers: primitive, semantic, component. Defined once in `frontend/tokens.css`; no raw hex anywhere else (enforced by a test, section 9).

### 4.1 Colour (semantic roles; values to be finalised against contrast checks)
- `--brand` crimson, kept from AIRC (`#d1304f` family), with `--brand-strong` for hover/pressed and link text, `--brand-soft` for tints. Link and text uses a darker step so text contrast is at least 4.5:1 on every surface.
- `--danger` moves to a clearly different role: a deeper, cooler red used **only** for destructive buttons, errors and "time is up". Brand actions never use it. Recording/live indicators use a dedicated `--live` token with a pulsing dot plus the word "Live".
- Status tokens each with `-bg`, `-fg`, `-border`: `success`, `warning`, `info`, `danger`, `neutral`. Every status shows icon + label, never colour alone.
- Neutrals: 10-step warm grey ramp; `--surface-0` (canvas), `--surface-1` (card), `--surface-2` (inset), `--border`, `--border-strong`, `--text`, `--text-muted` (at least 4.5:1), `--text-subtle` (only for non-essential text, at least 3:1 and never below 14px).
- Dark theme: designed together with light (desaturated tonal variants, not inversion), toggled by `prefers-color-scheme` plus a user setting in Settings. Arena projector uses the dark theme with a stage scale.
- Chart/Arena series colours: a colour-blind-safe 6-colour set plus shape/pattern cues for team identity (team = colour + shape + name, not colour alone).

### 4.2 Type
- UI and headings: keep Poppins (brand continuity) **or** move UI text to Inter (decision D2). Case documents and long help articles: a text serif (Source Serif 4 or Newsreader, self-hosted woff2, OFL). Tabular numerals on in tables, scores, timers.
- Scale (px / line-height): 12/16 caption (minimum, labels only), 14/20 small, 16/24 body, 18/28 lead, 20/28 h3, 24/32 h2, 32/40 h1, 48/52 display (Arena only). Stage scale for projector: 24 / 32 / 48 / 96 (clock).
- Reading column 65-75 characters; case body 17-18px / 1.7.

### 4.3 Space, shape, depth, motion
- Spacing: 4, 8, 12, 16, 24, 32, 48, 64.
- Radius: 3 values (`--r-sm` 8, `--r-md` 12, `--r-lg` 20) plus `--r-pill` for chips and buttons only where intentional.
- Elevation: 3 levels (none/border, raised, overlay). Blur effects removed except the modal scrim.
- Motion: 3 durations (instant 100, base 200, slow 320) and 2 easings; exit is about 65% of enter; only transform and opacity; hover scale removed from buttons (layout shift); `prefers-reduced-motion` already handled and kept.
- z-index scale: base 0, sticky 10, nav 20, dropdown 30, modal 40, toast 50, skip-link 60.
- Breakpoints: 360, 640, 1024, 1440; projector uses a separate stage layout, not a breakpoint.

### 4.4 Icons
One inline SVG sprite (Lucide or Phosphor, 1.5 px stroke, 20 px default, 24 px nav). Replace `☰ ✓ ↕ ↑ ↓` and emoji structure. Decorative icons `aria-hidden`; icon-only buttons have `aria-label`. Team avatars become shape+colour glyphs from the sprite.

## 5. Component library

Built as plain CSS classes plus tiny render helpers in a new `frontend/ui.js` (no framework, matches the current stack and CSP). Each component has all states: default, hover, focus-visible, active, disabled, loading, error.

Button (primary, secondary, quiet, danger; sm/md/lg; loading with spinner, width held) · IconButton · Field (label, helper, error, required, character count; text, textarea, select, file drop, radio-card, checkbox, switch) · Chip/Tag/Status badge · Card (flat, raised) and Section (no card) · Tabs (underline) and Segmented control · Stepper · Table (sticky header, sort, row actions, density, mobile stacked form) · List row · Dialog (native `<dialog>`; confirm, form, destructive-with-undo) · Toast (polite live region, 4-5 s, undo action) · Callout/Alert (info, warn, error, success) · Empty state · Skeleton · Progress (linear, stages, indeterminate) · Page header (title, breadcrumb, primary action, meta) · Menu/popover (account, overflow) · Timer/Clock (Arena) · Scoreboard row (Arena).

A living gallery at `#/styleguide` (dev only, not linked) shows every component in light and dark, for review and for visual-regression screenshots.

## 6. Information architecture and shell

### 6.1 New navigation (teacher app)
Desktop: left sidebar, grouped, with labels; collapses to icons under 1280.
- **Home**
- **Create** → New case
- **Library** → My cases, Study materials
- **Teach** → Case Arena
- **Discover** → Case ideas (Inbox becomes a notification bell, see D3)
- **Help**
- Account menu at the bottom (name, Settings, Appearance, Admin if allowed, Sign out) separated from navigation; Sign out is not in the primary list.

Mobile: bottom bar with 4 destinations (Home, Cases, Arena, Ideas) plus a centre "+ New" action; the Inbox bell sits in the top bar; everything else under an account/More sheet. Remove the second tabbar copy, the MutationObserver sync and the grid-column hack: one nav component renders both layouts.

Contextual: a breadcrumb or back link on all pages deeper than level 1 (Cases / *Case title* / Arena / Host). The case page gets an in-page action area "Teach this case": Study materials, Run in Arena, Share, Export, instead of making teachers hunt in the top nav.

### 6.2 Student/shared view and Arena play screens
No app chrome. Minimal header (case or game name, progress), one primary action, reading-first layout. Share link page shows privacy note once, collapsed after first view.

### 6.3 Admin
Keep a separate entry (`/admin`) but same tokens and components. Replace the horizontal 7-item top nav with a left sidebar (same shell component). Dense table density, filters, pagination, sticky bulk actions; destructive confirms use the shared dialog with typed confirmation for irreversible ones.

## 7. Screen-by-screen direction

**Sign in / Register / Shared-link landing.** Split layout reduced to a clean two-column on desktop, single column on mobile; brand panel is static (no gradient plate), benefits as 3 short lines; password manager friendly (`autocomplete`, paste allowed), show/hide password, inline errors with `aria-describedby`; invite-code field explained. A non-cognitive path (email link) is out of scope unless the backend offers it.

**Home.** Task-first dashboard: (1) "Continue" strip: cases writing/failed/needs review with progress and primary action; (2) primary create action once, not two equal cards; (3) "Today in class": upcoming/active Arena games; (4) "New ideas for you" (top 3 from Case ideas); (5) recent cases as a compact list. First run: a 3-step checklist (create a case, try the Arena demo, set topics) that disappears when done.

**New case wizard.** Stepper with back and draft autosave (restore on return). Step 1 source choice as radio-cards with icons (Link, File, Speak, Describe an idea, From case idea); progressive disclosure for context fields; step 2 shows what the AI understood, editable, with a confidence note; step 3 is the long wait (below).

**Case generation wait.** Shows stage list with plain-language stages, elapsed time and a realistic range, "You can leave this page; we'll email you and it will be in My cases." Failure: reason in plain words, retry, edit source, contact path. Never a bare red "Needs attention".

**My cases.** Search, filter by status/industry, sort, grid-or-list toggle; bulk select; row actions in an overflow menu; status badge with icon.

**Case view (core screen).** Reading layout: header (title, meta, status, primary "Teach this case"), sticky left outline (teaching note sections, exhibits, questions) on desktop, segmented tabs on mobile; serif body in a 70-character column; exhibits as scrollable tables with sticky header and tabular figures; claim chips (evidence, unsupported, assumption, inference) with icon + text and a legend; edit mode is an explicit toolbar (Save, Discard) with unsaved-changes guard using the shared dialog; print stylesheet kept and tested.

**Study materials.** Material types as a gallery with preview thumbnails; flashcards get keyboard (space flip, arrows) and a progress ring; infographic exported as PNG/PDF with alt text.

**Case ideas.** Tabs New / Dismissed (a "Show dismissed" toggle today); watchlists collapsed above or in a side panel; each idea shows score as a labelled meter (not a bare number), why it is case-worthy, source, and two actions (Create case, Dismiss) with undo; settings for topics in a side panel.

**Settings.** Sections: Profile, Password, Appearance (Light / Dark / System), Notifications, Data and privacy. Save per section with success confirmation.

**Help.** Searchable, sticky section nav, copy-able steps, screenshots with alt text. Contextual "?" links from the wizard and Arena.

**Case Arena (four modes, one system).**
- *Setup:* stepper (Teams, Rounds, Scoring, Review). Rubric weights as sliders with numeric inputs and a live total, "Advanced" collapsed.
- *Host console:* three zones: left = round control (start/next/pause/end with one primary action and a confirm for ending), centre = live team status grid, right = timer/join code/QR. Connection state and last-sync visible. Keyboard shortcuts documented.
- *Projector screen (stage theme):* dark, 10 m legibility (minimum 32 px text, 96 px clock), no hover or small controls, join code and QR always visible, round title, clock with colour **and** icon/word for "last minute" and "time up", animated only with opacity/transform and respecting reduced motion; leaderboard with rank change arrows plus text.
- *Team play (phone):* one task per screen, thumb-zone actions pinned at the bottom, sticky timer, draft autosave with visible "Saved" receipt, offline/reconnect banner, large 48 px targets, no horizontal scroll, safe-area padding.
- *Rankings/results:* podium plus full table with accessible alternative, share/export.

**Admin.** Overview with status cards (providers healthy, daily usage vs limit, failed jobs) and actionable alerts; providers table with test-connection and masked keys; users and invitations with search, filter, role badge, temp-password reveal-once pattern; usage as charts with table alternative and CSV export; audit log filterable with export.

## 8. Cross-cutting requirements

**Accessibility (release gate, WCAG 2.2 AA).** Contrast 4.5:1 text, 3:1 UI and focus; visible 2-3 px focus ring never obscured by sticky bars (`scroll-padding`); keyboard path for every flow including file drop, voice recording and Arena controls; native `<dialog>` with focus return; live regions for generation progress, round changes, timer thresholds (announce at 1 min and 10 s, not every second), validation errors and scores; error summary after failed submit; heading order; target size at least 44 px on touch; tables with captions and `aria-sort`; reduced motion, dark mode, 200% zoom and 320 px reflow; projector view tested for colour-blind simulation.

**Content and microcopy.** One voice: plain, instructional, no jargon (use "Teaching note", not "TN"). Buttons are verbs ("Create case", "Start round"). Errors say what happened and what to do next. Empty states explain value and give one action. Replace "Needs attention" with the actual state.

**Responsive.** 360, 768, 1024, 1440 and projector 1920. Tables degrade to stacked rows; wizard and Arena play are mobile-first.

**Performance.** Lazy-load `arena.js` and `materials.js` only on their routes; split `styles.css` into tokens/base/components/pages with `@layer`; remove backdrop-filter; font subset and `font-display: swap` (already), preload only the two critical weights; explicit image/QR dimensions to avoid layout shift; budgets: CSS under 60 KB gzip total on a page, LCP under 2.5 s on throttled mobile after warm server, CLS under 0.1.

**Security and constraints that must not regress.** Keep strict-CSP compatibility (`test_front_end_works_under_a_strict_content_security_policy`), escape every interpolated value (`esc()`), keep route and element ids/classes that `tests/test_frontend.py` and Python tests touch or update those tests with the change, keep print/export output.

## 9. Delivery plan

Principle: replace, don't layer ("one system"). Each phase is a mergeable, reviewable change that leaves the app working. Sizes are relative (S/M/L), not calendar estimates.

| Phase | Deliverable | Size | Exit criteria |
|---|---|---|---|
| 0. Baseline and decisions | Commit or stash the 6 uncommitted frontend files first; capture screenshots of every screen and viewport; run axe + Lighthouse and record scores; resolve decisions D1-D5 | S | Baseline report committed; decisions recorded here |
| 1. Foundations | `tokens.css` (light+dark), type scale and font additions, icon sprite, `@layer` structure, hex lint test | M | No raw hex outside tokens.css; contrast table in docs passes |
| 2. Component library | Components in section 5, `ui.js`, `#/styleguide` gallery | L | Every component has all states in light/dark; axe clean on gallery |
| 3. Shell and IA | New sidebar/mobile bar/account menu, breadcrumbs, route grouping, remove tabbar hack | M | Keyboard and screen-reader navigation verified; 360/768/1024 screenshots |
| 4. Teacher core flows | Home, wizard, generation wait, My cases, Settings | L | Task walkthrough passes (create case end to end on phone and laptop) |
| 5. Case view and materials | Reading layout, outline, claim chips, edit mode, print, materials, student shared view | L | Print output matches baseline; reading measure and contrast verified |
| 6. Case Arena | Setup, host console, projector stage, team play, rankings | L | Rehearsal with a real 30-person class or simulated 10 teams on phones; projector legibility check at distance |
| 7. Admin | Shell parity, tables, dialogs, usage charts | M | Admin test suite green; destructive flows use shared dialog |
| 8. Hardening | Full a11y pass (keyboard, NVDA/VoiceOver, zoom, reduced motion, colour-blind), perf budgets, cross-browser (Chrome, Safari iOS, Firefox, Edge), visual regression snapshots in CI, docs update (USER_GUIDE, help.js screenshots) | M | All release gates in section 10 |

Suggested order rationale: phases 1-3 unlock everything else and are low-risk; Arena (6) is deliberately after components exist because it currently has the most divergent CSS and the highest live-use risk.

## 10. Release gates (definition of done)

1. axe-core: zero serious/critical on every route in light and dark; Lighthouse accessibility at least 95, best practices at least 95.
2. Manual: keyboard-only completion of create case, run Arena game, admin invite; screen-reader pass on wizard, case view, Arena play.
3. Contrast report generated from tokens, all pairs pass.
4. No horizontal scroll at 320 px; no content hidden under fixed bars; 200% zoom works.
5. Performance budgets in section 8 met on throttled mobile.
6. `pytest` suite green (including strict-CSP front-end test); print and export unchanged or intentionally improved.
7. Visual-regression snapshots approved for the 6 surfaces at 3 viewports.
8. A moderated test with at least 5 faculty (create a case; run a game) and 1 rehearsal class for Arena, with task success and time recorded against the baseline.

## 11. Decisions needed from you

| # | Decision | Recommendation |
|---|---|---|
| D1 | Keep the crimson AIRC brand colour, or open it up? | Keep the crimson as brand, but separate it from danger red and use it sparingly (calmer, more academic). |
| D2 | Fonts: keep Poppins everywhere, or Poppins headings + Inter UI + serif for case reading? | Add a text serif for case reading; Inter for UI is optional, decide after a type specimen. |
| D3 | Inbox is a notification list (case ready, new ideas found). Keep it as a destination, or turn it into a bell with a popover and a full page reachable from it? | Bell in the header/account area; frees a primary nav slot. Case ideas stays its own page (watchlists plus events). |
| D4 | Dark mode in scope for v1? | Yes: the projector stage already needs it, so build it once. |
| D5 | Tooling: stay build-free (plain CSS + small JS helpers) or introduce a bundler/framework? | Stay build-free for this redesign. Revisit a framework only if a later feature needs it; migrating while redesigning doubles the risk. |
| D6 | Is `docs/AIRC-THEME-PROMPT.md` a hard university requirement, or a starting point? This plan deviates from it in these places: (1) a separate danger red and a `--live` token (new colours); (2) a text serif for case reading (new font); (3) radius scale 8/12/20 instead of the theme's radii; (4) removing glass blur, the body gradients, the gradient sidebar and hover-scale on buttons (theme section 6.8 and 7); (5) a dark theme and stage theme; (6) a new left-sidebar grouping (theme section 7.1 header pattern). | If it is a hard requirement, I will keep its tokens, glass and gradients and limit the work to IA, components, accessibility and Arena; deviations 1-6 then become optional proposals. If it is only a starting point, approve them individually. |

## 12. Risks

- Large `innerHTML` templates mean visual changes touch logic files; mitigate with small render helpers and one component at a time, plus the existing frontend tests.
- Arena is used live; a regression costs a class. Keep a feature switch or deploy outside class hours, and rehearse.
- Uncommitted changes exist in 6 frontend files today; baseline them before starting so the redesign diff is clean.
- Dark mode doubles contrast verification; generate it from tokens rather than by hand.
- The current design was a deliberate previous redesign (commits "AIRC app-screen redesign", "flatten the design"); this plan changes direction on glass, gradients and colour semantics, so confirm D1/D6 before phase 1.
