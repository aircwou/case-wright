# UI QA report

Scope: the redesigned Casewright front end (shell, teacher flows, case reading, Case Arena, admin, landing page) checked against `docs/UI-UX-REDESIGN-PLAN.md`. Method: static scripts over `frontend/`, WCAG contrast computed from `tokens.css`, and headless Edge driven by puppeteer-core with axe-core 4 injected. The dev server on port 8000 went down during the audit and was not touched; a private copy ran on port 8010 (own database copy, stopped at the end).

## What was audited

- Code integrity: `node --check` on every `frontend/*.js` (all pass); duplicate top-level names across app, ui, theme, help, materials, arena, styleguide and quiz (none); `app.js` route table and `router()` intact; `index.html` script and link order, every referenced file exists.
- CSS hygiene: undefined `var(--x)`, unused tokens, raw colours outside `tokens.css`, dead selectors.
- Tokens: dark block and `prefers-color-scheme` block compared by value (identical). Contrast computed for about 70 text and UI pairs in light and dark.
- Routes, light and dark, axe on each: login, register, privacy, home, new (error state, step 1, step 2, generation wait), cases, case (all 7 tabs, edit mode, unsaved-changes dialog, print), materials, arena list, game setup, host console (lobby and live round), projector screen, player join, rankings, monitor, inbox, settings, help, styleguide, shared student view (overview, exhibits, cards, infographic), every admin section plus the re-authentication dialog, landing page, and (read-only) the quiz list, setup and join routes.
- Widths: 320, 360, 768, 1024, 1280, 1920 for the signed-in routes; 320, 360, 390, 768, 1280 for the landing page; 1920x1080 and 1280x720 for the projector.
- Keyboard: route change moves focus to the page heading, skip link, account menu and bell (open, Escape, focus returns), Teach menu, edit mode, unsaved-changes dialog (Escape keeps editing, focus returns), admin dialog focus.
- Reduced motion: no running infinite animation under `prefers-reduced-motion: reduce`.

## Defects found and fixed

Accessibility
- Account button had no accessible name on phones (axe critical): the name span was `display: none`; now visually hidden.
- Demo banner sat outside any landmark: now `role="region"` with a label.
- Projector screen had a `<main>` nested inside `<main>` (3 landmark violations): inner element is now a `div`.
- Rankings table scroll region was not focusable (axe serious): all arena, materials and styleguide `.table-wrap` regions now carry `tabindex="0"`, `role="region"` and a label, matching the case exhibit tables.
- Heading order: privacy notice (h1 to h3) and study-material cards (h1 to h3) now use h2.
- Shared student view and infographic: pager button caption used `opacity: .85`, giving contrast 3.95:1 (light) and 4.41:1 (dark); opacity removed. Infographic `article` had a disallowed `role="group"`.
- Landing page brand link had an `aria-label` that did not contain its visible text (axe serious); removed.
- Token contrast: `--text-subtle` was 4.44:1 on the page canvas and 4.18:1 on inset surfaces; now `#6c6570` (4.85:1 and 5.15:1). Hover fills for danger, ok and rec buttons mixed with black, which dropped dark-theme text under 4.5:1; they now mix with `--text`.
- Bell unread count was 11px; now 12px.

Layout and responsive
- Settings, Appearance control overflowed the card at 320px (page scrolled sideways); segmented control now shares the width on narrow phones.
- Home checklist squeezed its titles into a narrow column on phones; action buttons now wrap below.
- Case document used a card inside a padded column on phones; padding and title size reduced so the text column is wider.
- Host console: three columns at 1100px left a 290px middle column; two columns until 1500px, three above, with no empty gap under the first column.
- Projector: rubric chips pushed the page 43px past 1080px, so it would scroll on a projector; now fits exactly (scroll height 1080).
- Game list rows: status pills sat at different x positions; title column now grows.
- Game plan page: an empty "Saved" status slot indented the buttons, and the step list was indented 8px; both aligned.
- Breadcrumbs: separator wrapped alone on phones and the trail touched the page title; long items now ellipsise and the trail has spacing.
- Landing page at 320 and 390: the "Create account" button wrapped onto two lines and Sign in was hidden; the bar now shows Sign in on phones (Create account stays as the first hero button).
- Touch targets: home card links, admin overview card links, sortable column headers now 44px on touch widths.

Consistency and cleanup
- Two breadcrumb components merged: `.breadcrumb` removed, Arena and the style guide migrated to `.crumbs`.
- Legacy alias tokens removed from `tokens.css` and `components.css` (about 35 names, none used; `--muted-foreground` migrated to `--text-muted`). Dead rules removed (`.demo-banner`, `.own-source`, `.defs`).
- Sign-in and register: small "What is Casewright?" link to `/welcome`, and a compact brand mark on phones where the brand panel is hidden.

## Measured results

- axe, serious or critical, after fixes: 0 on every route and theme listed above (admin: 0 across 7 sections, 4 breakpoints). Before the fixes the run found: 1 critical (account button, every signed-in route at 360), serious: rankings scroll region, landing brand link, shared-view contrast (all four pages, both themes), plus moderate: banner landmark (all routes), 3 projector landmark issues, heading order on 3 pages. Remaining minor or moderate: heading order on the quiz list (see below).
- Horizontal overflow: none at 320, 360, 768, 1024, 1280, 1920 after the settings fix (one overflow of 20px at 320 before).
- Text under 12px: none outside one bell badge, now fixed.
- Contrast: 0 failures after fixes in light and dark across text/background, status, nav, brand and focus pairs. Not counted as failures: focus ring on the brand fill (1.16:1 light, 1.80:1 dark) because the ring is drawn offset on the surrounding surface; nav ring uses `--focus-on-dark`.
- Tests: `tests/test_frontend.py tests/test_admin.py tests/test_accounts.py tests/test_arena.py tests/test_arena_class.py`: 85 passed. Note: the `-p no:logging` flag in the brief breaks `test_email_api` (it needs `caplog`); run without that flag.

## Not done or open

- Lazy-loading `arena.js` and `materials.js` was skipped: `tests/test_frontend.py` loads scripts directly in Node and the router calls them synchronously. Owner: front end; a safe version needs a small loader plus a test change.
- Fonts: all files listed in `fonts.css` exist; whether Poppins 700 and italic 400 are used on every page was not measured.
- Quiz (read-only review, the quiz agent owns the files): list page `/quiz` has an h3 directly after the h1 (axe moderate). No overflow, no serious axe issue on the quiz list, setup or join routes at 360 and 1280 in both themes. The live quiz host, projector and play states were not driven.
- Not exercised: generation failure state, edit-mode unsaved dialog on touch, bell popover with real messages, toast announcements, countdown announcements at thresholds, admin row action menu (the "more" button did not open under automation), screen-reader output (no AT available).
- Stat-card text links, inline links in paragraphs and the style guide samples are under 44px by design (WCAG 2.5.8 inline exception).
- The dev server on port 8000 was down when this audit resumed; the lead should restart it to pick up the changes (no backend files were edited).
