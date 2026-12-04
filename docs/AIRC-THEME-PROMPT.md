---
name: airc-theme
description: Convert any project's UI into the AIRC (AI Research Centre, Woxsen University) 2026 website design theme. Use when the user asks to apply, convert to, or match the "AIRC theme" / "AIRC design".
---

# AIRC Design Theme: Conversion Prompt

## Kem vaparvu (How to use)

**Rit 1: koi pan project ma.** Aa file project na root folder ma copy karo ane prompt lakho:

```text
AIRC-THEME-PROMPT.md vaanch ane aa project ni design AIRC theme ma convert kar.
```

Ek j page ke component mate:

```text
AIRC-THEME-PROMPT.md follow karine fakt pricing page AIRC theme ma convert kar.
```

**Rit 2: badha project ma kayam mate (Claude Code skill).** Aa file ne `C:\Users\<tamaru-user>\.claude\skills\airc-theme\SKILL.md` tarike copy karo. Pachi koi pan project ma fakt lakho: `/airc-theme` athva `aa project ne AIRC theme ma convert kar`.

Source of truth: AIRC website repo (v1.32.13), `app/globals.css`, `brain/03-design-system.md`, `components/ui/*`.

---

# PROMPT (instructions for the AI agent)

You are a senior design engineer. Convert the UI of **this project** into the **AIRC 2026 design theme** defined below. The result must look like it was built by the same team as the AIRC website, while the product keeps its own content and behaviour.

## 0. Hard rules

1. **Change presentation only.** Do not change business logic, data fetching, APIs, database, auth, routes, form field names, validation, analytics or SEO metadata.
2. **Keep the project's own content and brand identity**: name, logo, copy, images. Never insert the AIRC or Woxsen logo, name or text unless the user says this is an AIRC project.
3. **Keep the project's stack.** Do not migrate frameworks. Express the theme in what the project already uses (Tailwind v4, Tailwind v3, plain CSS, SCSS, CSS Modules, styled-components, MUI, Bootstrap, Flutter, React Native…).
4. **Tokens first.** Define the tokens once, then reference them. No scattered hex values in components.
5. **No new dependency** without asking. Everything below works with plain CSS and a few lines of JS. `lenis` (smooth scroll) and a WebGL shader are optional extras.
6. **One system.** One card, one input, one CTA shape, one hero pattern. Replace the old styles; do not leave two design languages side by side.
7. Where this document does not cover a component, derive it from the same tokens, radii, glass and motion. Do not invent a new colour or radius.

## 1. Workflow (follow in order)

1. **Audit.** Find the stack, global styles, theme config, shared components and every page/route. Take "before" screenshots if you can run the app.
2. **Map and plan.** Write a short table: existing token/component → AIRC equivalent. List the files you will change. Note anything that cannot be mapped. Show this plan to the user before editing if the project has more than ~5 screens; otherwise proceed.
3. **Foundation.** Fonts, tokens, global base styles, utility classes (sections 2–5).
4. **Primitives.** Buttons, inputs, cards, badges, chips, tabs, dialogs, dropdowns, tables (section 6).
5. **Layout.** Header, hero, section headings, section rhythm, footer, mobile navigation (section 7).
6. **Motion** (section 8).
7. **Verify** (section 11) and report what changed, with anything you skipped.

## 2. Design character

Light, white, generous, **indigo-led**. Content sections sit on white. Heroes, feature bands, newsletter/CTA blocks and the footer are **inset rounded gradient plates** (deep navy → indigo, with peach/lilac light only inside the gradient). Floating chrome (header, menus, mobile bar) is **dark liquid glass**. Cards are **frosted white glass** with an indigo-tinted hairline. Corners are **smoothed squircles**. CTAs are **pills**. One font family: **Poppins**.

## 3. Tokens

### 3.1 CSS variables (canonical; use in any stack)

```css
:root {
  /* palette */
  --airc-black: #1e1e1e;      /* text */
  --airc-white: #f1f1f1;      /* text on dark */
  --airc-dark-gray: #747474;
  --airc-light-gray: #c6c6c6;
  --airc-gray-500: #667085;   /* muted body text */
  --airc-indigo: #5055ff;     /* primary, accent, focus ring, CTA */
  --airc-indigo-deep: #3a3784;
  --airc-lavender: #cfc9f7;   /* soft filled CTA on dark plates */
  --airc-peach: #fbc6b7;      /* gradients and charts only */
  --airc-lilac: #e9bbef;      /* gradients and charts only */
  --airc-ink: #0a0713;        /* dark glass tint */

  /* semantic */
  --background: #ffffff;
  --foreground: var(--airc-black);
  --card: #ffffff;
  --card-foreground: var(--airc-black);
  --popover: #ffffff;
  --popover-foreground: var(--airc-black);
  --primary: var(--airc-indigo);
  --primary-foreground: #ffffff;
  --secondary: #f5f5f7;
  --secondary-foreground: var(--airc-black);
  --muted: #f5f5f7;
  --muted-foreground: var(--airc-gray-500);
  --accent: var(--airc-indigo);
  --accent-foreground: #ffffff;
  --destructive: oklch(0.577 0.245 27.325);
  --destructive-foreground: oklch(0.985 0 0);
  --border: #e6e6e8;
  --input: #e6e6e8;
  --ring: var(--airc-indigo);
  --chart-1: var(--airc-indigo);
  --chart-2: var(--airc-indigo-deep);
  --chart-3: var(--airc-lilac);
  --chart-4: var(--airc-peach);
  --chart-5: var(--airc-light-gray);
  --success: #027a48;
  --success-soft: #ecfdf3;

  /* shape */
  --radius: 0.75rem;          /* controls: 12px */
  --radius-card: 20px;
  --radius-panel: 20px;       /* 30px from 1024px */

  /* type */
  --font-sans: "Poppins", ui-sans-serif, system-ui, -apple-system, "Segoe UI", Roboto, sans-serif;
  --font-mono: "Geist Mono", ui-monospace, SFMono-Regular, Menlo, Consolas, monospace;
}

@media (min-width: 1024px) {
  :root { --radius-panel: 30px; }
}
```

### 3.2 Tailwind v4 (add after the variables)

```css
@theme inline {
  --color-background: var(--background);
  --color-foreground: var(--foreground);
  --color-card: var(--card);
  --color-card-foreground: var(--card-foreground);
  --color-popover: var(--popover);
  --color-popover-foreground: var(--popover-foreground);
  --color-primary: var(--primary);
  --color-primary-foreground: var(--primary-foreground);
  --color-secondary: var(--secondary);
  --color-secondary-foreground: var(--secondary-foreground);
  --color-muted: var(--muted);
  --color-muted-foreground: var(--muted-foreground);
  --color-accent: var(--accent);
  --color-accent-foreground: var(--accent-foreground);
  --color-destructive: var(--destructive);
  --color-destructive-foreground: var(--destructive-foreground);
  --color-border: var(--border);
  --color-input: var(--input);
  --color-ring: var(--ring);
  --color-airc-black: var(--airc-black);
  --color-airc-white: var(--airc-white);
  --color-airc-gray-500: var(--airc-gray-500);
  --color-airc-indigo: var(--airc-indigo);
  --color-airc-indigo-deep: var(--airc-indigo-deep);
  --color-airc-lavender: var(--airc-lavender);
  --color-airc-peach: var(--airc-peach);
  --color-airc-lilac: var(--airc-lilac);
  --radius-sm: calc(var(--radius) - 4px);
  --radius-md: calc(var(--radius) - 2px);
  --radius-lg: var(--radius);
  --radius-xl: calc(var(--radius) + 8px);
  --font-sans: "Poppins", ui-sans-serif, system-ui, sans-serif;
  --font-mono: "Geist Mono", ui-monospace, monospace;
}
```

### 3.3 Tailwind v3

Extend `theme.colors` with the same names pointing at `var(--…)`, set `fontFamily.sans` to Poppins and `borderRadius` to the values above. Opacity modifiers on `var()` colours do not work in v3; where you need them, store RGB channels.

## 4. Typography

- **Poppins** for everything (300, 400, 500, 600, 700, 800, italic 400). **Geist Mono** for code. Self-host if the framework allows (`next/font`, `@fontsource/poppins`); otherwise Google Fonts with `display=swap`.

| Role | Size / line height | Weight | Tracking |
|---|---|---|---|
| Landing hero H1 | 34px → 48 (≥640) → 64 (≥1024) → 72 (≥1280) → 80 (≥1536), lh 1.15 | 500 | -0.05em |
| Inner page H1 | 34 → 46 (≥640) → 56 (≥1024), lh 1.1 | 700 | -0.025em |
| Section H2 | 28/1.2 → 32/40 (≥640) | 700 | -0.01em |
| Heading 2 | 24/32 | 700 | 0 |
| Heading 3 / card title | 18–20 / 1.3–26px | 700 | 0.15px |
| Subtitle | 16/24 | 400 | 0.15px |
| Body | 15–16 / 24 | 400 | 0 |
| Body small | 14/18 (long text lh 1.6) | 400 | 0.25px |
| Caption / eyebrow | 12/18 | 500 | 0.4px, indigo |
| Hero eyebrow (on dark) | 13px uppercase | 600 | 1.4px, white 75% |

Highlight a key phrase in a heading by colouring only those words indigo.

## 5. Global CSS (copy into the global stylesheet)

```css
html { -webkit-text-size-adjust: 100%; scroll-padding-top: 6rem; }
body { background: var(--background); color: var(--foreground); font-family: var(--font-sans); -webkit-font-smoothing: antialiased; }
a, button, summary, label, select, [role="button"] { touch-action: manipulation; -webkit-tap-highlight-color: transparent; }
button:not(:disabled), [role="button"] { cursor: pointer; }
:where(a, button, input, select, textarea, summary, [tabindex]):focus-visible { outline: 2px solid var(--airc-indigo); outline-offset: 2px; }
:where(h1, h2, h3) { text-wrap: balance; }
:where(p, li) { text-wrap: pretty; }
::selection { background: color-mix(in oklab, var(--airc-indigo) 25%, transparent); }
@media (max-width: 767px) {
  input:not([type="checkbox"]):not([type="radio"]):not([type="range"]), select, textarea { font-size: 16px; }
}
@media (prefers-reduced-motion: reduce) {
  *, *::before, *::after { animation-duration: .01ms !important; animation-iteration-count: 1 !important; transition-duration: .01ms !important; scroll-behavior: auto !important; }
}

/* Corner smoothing (squircle), sitewide. Do not wrap in @supports. Unsupported browsers show normal round corners. */
*, *::before, *::after { corner-shape: squircle; }
[class*="rounded-full"], [class*="rounded-[50%]"], [class*="rounded-[9999px]"], .pill, .circle { corner-shape: round; }
/* Add every non-Tailwind pill/avatar/dot class of this project to the line above. */

.hide-scrollbar { scrollbar-width: none; }
.hide-scrollbar::-webkit-scrollbar { display: none; }

/* Layout */
.section-shell { width: 100%; max-width: 1440px; margin-inline: auto; padding-inline: 1.5rem; }
@media (min-width: 640px)  { .section-shell { padding-inline: 2.5rem; } }
@media (min-width: 1024px) { .section-shell { padding-inline: var(--inset, 3rem); } }

.panel-wrap { padding: 12px; }
.panel { position: relative; isolation: isolate; overflow: hidden; max-width: 1920px; margin-inline: auto; border-radius: var(--radius-panel); color: #fff; }
@media (min-width: 1024px) { .panel-wrap { padding: 18px; } }

/* Gradient plates (CSS reconstructions of the AIRC SVG mesh panels) */
.mesh-hero {
  background:
    radial-gradient(55% 45% at 100% 100%, #fac6bc 0%, transparent 70%),
    radial-gradient(50% 45% at 72% 95%, #f4c3e5 0%, transparent 70%),
    radial-gradient(45% 50% at 100% 30%, rgba(141, 108, 111, .75) 0%, transparent 70%),
    linear-gradient(180deg, #0a0918 0%, #1d1c35 25%, #504fcc 55%, #5a5bf0 80%, #4f53ea 100%);
}
.mesh-footer {
  background:
    radial-gradient(60% 60% at 100% 85%, #ddada6 0%, transparent 70%),
    radial-gradient(40% 55% at 70% 90%, #a67dca 0%, transparent 70%),
    radial-gradient(50% 55% at 100% 0%, #6d5758 0%, transparent 70%),
    linear-gradient(180deg, #1c183b 0%, #332c68 28%, #3735a8 55%, #4b4fe6 100%);
}
.mesh-deep {      /* "why partner" style: near black with an indigo bloom */
  background:
    radial-gradient(40% 70% at 25% 50%, #36266b 0%, transparent 70%),
    #05040a;
}
.mesh-indigo {    /* inner page hero */
  background: linear-gradient(180deg, #020208 0%, #13143d 28%, #242573 55%, #2f3197 75%, #4043cc 100%);
}
.mesh-navy {      /* research / calm hero */
  background: linear-gradient(180deg, #1d1d29 0%, #1c1a45 30%, #1b1860 60%, #1a158a 100%);
}
.mesh-violet {    /* high energy hero */
  background: linear-gradient(165deg, #05040f 0%, #140f4a 35%, #2c1fc2 72%, #4b3cf0 100%);
}
.mesh-cyan {      /* landing hero alternative (static fallback of the grain shader) */
  background: radial-gradient(circle at 50% 35%, #0b92d0 0%, #000a0f 70%);
}

/* Surfaces */
.surface-glass {
  border-radius: 20px; border: 1px solid rgba(255,255,255,.8); background: rgba(255,255,255,.62);
  -webkit-backdrop-filter: blur(20px) saturate(170%); backdrop-filter: blur(20px) saturate(170%);
  box-shadow: 0 0 0 1px rgba(80,85,255,.08), 0 10px 36px -14px rgba(40,40,120,.2), inset 0 1px 0 rgba(255,255,255,.7);
  transition: box-shadow .25s ease, border-color .25s ease, background-color .25s ease;
}
a.surface-glass:hover, button.surface-glass:hover, .surface-glass[data-interactive]:hover {
  border-color: rgba(80,85,255,.45); background: rgba(255,255,255,.78);
  box-shadow: 0 0 0 1px rgba(80,85,255,.2), 0 16px 40px -14px rgba(80,85,255,.32), inset 0 1px 0 rgba(255,255,255,.8);
}
.surface-gradient {
  position: relative; overflow: hidden; border-radius: 20px; border: 1px solid rgba(255,255,255,.14); color: #fff;
  background: radial-gradient(70% 90% at 100% 0%, rgba(80,85,255,.55), transparent 70%), linear-gradient(165deg, #05040f 0%, #140f4a 55%, #2c1fc2 100%);
  box-shadow: 0 18px 44px -18px rgba(44,31,194,.55), inset 0 1px 0 rgba(255,255,255,.18);
}
.field-glass {
  border-radius: 12px; border: 1px solid rgba(80,85,255,.16); background-color: rgba(255,255,255,.66);
  -webkit-backdrop-filter: blur(12px) saturate(160%); backdrop-filter: blur(12px) saturate(160%);
  box-shadow: inset 0 1px 0 rgba(255,255,255,.7);
  transition: border-color .2s ease, box-shadow .2s ease, background-color .2s ease;
}
.field-glass:hover { border-color: rgba(80,85,255,.32); }
.field-glass:focus, .field-glass:focus-visible, .field-glass:focus-within {
  outline: none; border-color: #5055ff; background-color: rgba(255,255,255,.9); box-shadow: 0 0 0 3px rgba(80,85,255,.18);
}
.glass-panel {
  background: rgba(255,255,255,.58); border: 1px solid rgba(255,255,255,.75);
  -webkit-backdrop-filter: blur(20px) saturate(170%); backdrop-filter: blur(20px) saturate(170%);
  box-shadow: 0 10px 36px -14px rgba(40,40,120,.2), inset 0 1px 0 rgba(255,255,255,.7);
}
.airc-glass      { background: rgba(255,255,255,.14); border: 1px solid rgba(255,255,255,.22); -webkit-backdrop-filter: blur(18px) saturate(140%); backdrop-filter: blur(18px) saturate(140%); }
.airc-glass-dark { background: rgba(12,10,30,.42);    border: 1px solid rgba(255,255,255,.12); -webkit-backdrop-filter: blur(16px) saturate(130%); backdrop-filter: blur(16px) saturate(130%); }

/* Liquid glass: dark floating chrome */
.liquid-plate { position: absolute; inset: 0; isolation: isolate; overflow: hidden; border-radius: inherit; background: rgba(10,7,19,.7); box-shadow: 0 28px 70px rgba(10,7,40,.45); }
.liquid-glass-distort {
  position: absolute; inset: 0; background: rgba(255,255,255,.05);
  -webkit-backdrop-filter: blur(16px) saturate(160%);
  backdrop-filter: blur(16px) saturate(160%);
  backdrop-filter: blur(4px) saturate(180%) url(#airc-liquid-glass);
}
.liquid-glass-sheen {
  position: absolute; inset: 0;
  background: linear-gradient(135deg, rgba(255,255,255,.32) 0%, rgba(255,255,255,.04) 28%, rgba(255,255,255,0) 55%, rgba(255,255,255,.1) 100%);
  box-shadow: inset 0 1px 1px rgba(255,255,255,.65), inset 0 -1px 1px rgba(255,255,255,.12), inset 1px 0 1px rgba(255,255,255,.22), inset -1px 0 1px rgba(255,255,255,.1), inset 2px 2px 6px -3px rgba(120,200,255,.35), inset -2px -2px 6px -3px rgba(255,120,200,.3);
}
```

SVG filter needed once in the document for `.liquid-glass-distort`:

```html
<svg aria-hidden="true" width="0" height="0" style="position:absolute;overflow:hidden">
  <filter id="airc-liquid-glass" x="-20%" y="-20%" width="140%" height="140%" color-interpolation-filters="sRGB">
    <feTurbulence type="fractalNoise" baseFrequency="0.01 0.015" numOctaves="2" seed="7" result="noise"/>
    <feGaussianBlur in="noise" stdDeviation="4" result="softNoise"/>
    <feDisplacementMap in="SourceGraphic" in2="softNoise" scale="42" xChannelSelector="R" yChannelSelector="G"/>
  </filter>
</svg>
```

Liquid plate structure: a rounded relative wrapper → `.liquid-plate` (contains the distort and sheen spans) → content above it (`position: relative; z-index: 10`) with a `1px solid rgba(255,255,255,.1)` border.

## 6. Components

### 6.1 Buttons (CTA)
- Every CTA: height **48px, 52px from 640px**; `border-radius: 9999px`; padding-inline 24px → 32px; **15px / 600**.
- **Primary (on white):** indigo fill, white text. Hover scale 1.05 (or opacity .9), active scale .95.
- **Secondary (on white):** `1px solid var(--border)`, dark text.
- **Primary on dark plate:** white fill, text `#12121f`. Accent variant: `#cfc9f7` fill, text `#251d6e`.
- **Secondary on dark plate:** border white 20–35%, background transparent or white 10% with blur, white text.
- Small controls (filters, toolbar): height 40–44px; they are not CTAs.
- Two buttons side by side on phones: `grid-template-columns: 1fr 1fr`, same height; use a short label if needed.
- Optional soft gradient button: `linear-gradient(90deg,#3b5cb5 0%,#568fd9 33%,#7fa5dd 52%,#aa89c6 100%)`, text `#f6eeff`, height 40px, radius 35px, 600, tracking 1.25px.
- Loading state: an inline rotating arc spinner inside the busy button. No full-page loaders.

```css
.btn-airc { display:inline-flex; align-items:center; justify-content:center; gap:8px; height:48px; padding-inline:24px; border-radius:9999px; corner-shape:round; border:1px solid transparent; font:600 15px/1 var(--font-sans); transition:transform .2s ease, opacity .2s ease, background-color .2s ease; }
@media (min-width:640px) { .btn-airc { height:52px; padding-inline:32px; } }
.btn-airc:active { transform:scale(.95); }
.btn-airc:disabled { opacity:.5; pointer-events:none; }
.btn-primary { background:var(--airc-indigo); color:#fff; }
.btn-primary:hover { transform:scale(1.05); }
.btn-secondary { border-color:var(--border); color:var(--airc-black); background:transparent; }
.btn-secondary:hover { background:var(--secondary); }
.btn-on-dark { background:#fff; color:#12121f; }
.btn-on-dark:hover { opacity:.9; }
.btn-ghost-dark { border-color:rgba(255,255,255,.35); color:#fff; }
.btn-ghost-dark:hover { background:rgba(255,255,255,.1); }
```

### 6.2 Cards
- Default card: `.surface-glass`, padding 20–30px. Never a hand-made flat grey box.
- Brand/feature card: `.surface-gradient`.
- **Whole card is one link** (title link with a stretched `::after`). Title turns indigo on hover.
- "Open" affordance: 36px square, radius 9px, `--airc-black` background, white "+"; on card hover rotates 90° and turns indigo.
- White surfaces behind glass need a little colour to read: use the canvas in 6.8 for app screens.

### 6.3 Inputs, select, textarea
`.field-glass`, height 44–48px, radius 12px, 16px text on phones. Visible label always. Errors in `--destructive` with text, not colour alone.

### 6.4 Chips, tags, badges
- Outline tag: height 38px, pill, `1px solid var(--border)`, padding-inline 16px, 14px dark text, gap 10px.
- Tag group title: 14px/18px bold with a bottom hairline and 9px padding.
- Chip on dark: pill, border white 15%, background white 5%, 12px/500 text at white 90%, white icon, chevron that nudges 2px right on hover.
- "New" badge: background `#ecfdf3`, text `#027a48`, 9px, padding 2px 5px, pill.

### 6.5 Accordion / FAQ
Two-column grid from 768px, 22px gap. Each item is a `.surface-glass`; trigger min-height 83px, padding 30px, 14px question; answer 14px, lh 1.6, grey-500. `aria-expanded` required.

### 6.6 Tabs, dropdowns, dialogs
- Tabs: pill track (white 45%, white border, blur); active tab is a white pill with `0 6px 16px -8px rgba(40,40,120,.35)`. On small screens the row scrolls inside the pill.
- Dropdown / select menu: radius 16px, white 92%, blur 20px, shadow `0 0 0 1px rgba(80,85,255,.1), 0 18px 40px -12px rgba(30,30,60,.22)`.
- Dialog: radius 24px, white 86%, blur 24px, shadow `0 0 0 1px rgba(80,85,255,.1), 0 30px 80px -20px rgba(20,16,70,.45)`. Below 640px it becomes a **bottom sheet**: full width, radius `26px 26px 0 0`, max-height 92dvh, safe-area bottom padding.

### 6.7 Tables
Header row: soft white background, 12px/600 uppercase, tracking .04em, grey-500. Row hover white 55%. Below 768px rows stack into cards: header hidden, each cell shows its column label (`data-label`, 11px uppercase grey), first cell is the left-aligned row title.

### 6.8 App / dashboard / admin screens
- Canvas:
```css
.console-canvas { background: radial-gradient(55% 45% at 6% 0%, rgba(80,85,255,.24), transparent 70%), radial-gradient(40% 40% at 96% 8%, rgba(0,184,217,.2), transparent 70%), radial-gradient(45% 45% at 86% 100%, rgba(251,198,183,.5), transparent 70%), radial-gradient(38% 40% at 22% 96%, rgba(233,187,239,.45), transparent 70%), #f3f3f8; }
```
- White/glass cards (20px, `#e6e6e8` or white hairline), indigo primary, pill controls.
- Sidebar: dark gradient plate (`.mesh-violet`); controls are pills with `1px solid rgba(255,255,255,.2)`, `linear-gradient(180deg, rgba(255,255,255,.17), rgba(255,255,255,.07))`, 13px/500; the current page is a solid white pill with dark 600 text.
- Neutral scale: `#d3d3d9`, `#98a2b3`, `#667085`, `#4d5262`, `#363a48`, `#262a36`, `#1e1e1e`. No black buttons, no foreign slate palette.
- Below 1024px: hide the sidebar; floating dark-glass bottom tab bar with a raised indigo menu button that opens a drawer; slim top app bar; content bottom padding ≥ 104px.

## 7. Layout patterns

### 7.1 Header
- Fixed, inset 12px (18px from 1024px), max-width 1956px, centred.
- A single glass bar: radius 20px → 30px, `1px solid rgba(255,255,255,.14)`, blur 12px, shadow `0 8px 32px rgba(10,7,40,.25)`, padding 8/16px → 12/32px.
- Background `rgba(255,255,255,.06)` over the hero; once scrolled `rgba(10,7,19,.55)`. If a page has no dark hero, use the scrolled style from the start.
- Logo left (about 52px high), links centred, secondary mark or action right.
- Links: 14px (16px from 1280) / 700, white, hover opacity .8, chevron 12px rotates 180° when open.
- Mega menu: liquid plate, radius 30px, ~338px wide (660px with a second column), 16px bold title, icon + label + description rows with radius 10px and `white 10%` hover.

### 7.2 Mobile navigation (below 1024px)
Top glass bar keeps only logos. A **floating bottom bar** (`fixed; left/right 16px; bottom 16px + safe area; max-width 420px`) in liquid glass, radius 20px, two links either side and a raised **56px round indigo menu button** (shadow `0 10px 28px rgba(80,85,255,.5)`). It opens a glass drawer card above the bar (radius 28px, max-height 70vh, scrolls) with collapsible groups separated by white 10% hairlines. Footer and last section must clear the bar (≥96px).

### 7.3 Hero
- Always `.panel-wrap > .panel.<mesh>`; never a full-bleed square-edged banner. Every page opens with a hero; build **one** reusable hero component.
- **Inner page hero:** centred; breadcrumb (13px, white 70%) or eyebrow; H1; one subline (max 720px, 15→17px, lh 1.6, white 85%); up to two pill buttons. Content-sized: padding `112px top / 56px bottom`, from 1024px `136px / 72px`. No viewport-height lock, no dead gradient.
- **Landing hero:** two columns from 1024px: left badge pill, big H1 (weight 500), subline white 80%, quick-link chips, two CTAs; right a media card (square, radius 20→30px, `1px solid rgba(255,255,255,.15)`, bottom dark fade with caption). Hide the badge below 640px. Background `.mesh-cyan` or `.mesh-hero`; add a dark overlay wherever text would sit on a light part of the gradient.

### 7.4 Sections
- Section heading block: indigo caption eyebrow → bold H2 (max 46rem) → grey-500 subtitle (max 38rem), gap 8px. Left-aligned with the action on the same row from 768px, or fully centred.
- Vertical padding 48px → 64px (≥640). Large sections 56→80 or 64→96. Never stack a gap plus a big margin.
- Grid gaps 16–24px on phones, up to 40–54px on desktop.
- Useful compositions: sticky intro rail (≈400px) beside a 2-column list; centred card grid; one `.mesh-deep` feature panel mid-page; a `.mesh-hero` newsletter/CTA panel before the footer.
- Logo strip: CSS marquee, 28s linear, pauses on hover, off under reduced motion.

### 7.5 Footer
`.panel-wrap > .panel.mesh-footer`: brand column (≈220px: logo, tagline, address) plus up to five link columns (two per row on phones, three at 640px, five from 1024px). Headings 16px bold white; links 14px white 90%, underline on hover.

## 8. Motion

- **Scroll reveal:** content rises and un-blurs once.

```css
.reveal { opacity:0; transform:translateY(28px); filter:blur(14px); transition:opacity .9s cubic-bezier(.22,1,.36,1), transform .9s cubic-bezier(.22,1,.36,1), filter .9s cubic-bezier(.22,1,.36,1); }
.reveal.is-visible { opacity:1; transform:none; filter:none; }
@media (max-width:1023px) { .reveal { transform:translateY(16px); filter:none; transition-duration:.6s; } }
@media (max-width:639px)  { .reveal { transform:translateY(12px); transition-duration:.5s; transition-delay:0ms !important; } }
@media (prefers-reduced-motion:reduce) { .reveal { opacity:1; transform:none; filter:none; transition:none; } }
@keyframes hero-rise { from { transform:translateY(14px); } to { transform:translateY(0); } }
.hero-rise { animation:hero-rise .7s cubic-bezier(.21,.47,.32,.98) both; }
```

```js
// One shared observer. In React/Vue/etc. wrap this in a <Reveal delay> component.
const io = new IntersectionObserver((entries) => {
  for (const e of entries) {
    if (!e.isIntersecting) continue;
    e.target.classList.add("is-visible");
    io.unobserve(e.target);
  }
}, { threshold: 0.15, rootMargin: "0px 0px -10% 0px" });
document.querySelectorAll(".reveal").forEach((el) => io.observe(el));
```

- Hero content uses `hero-rise` (transform only, delays 0 / .1 / .2 / .3s). Never hide the hero heading with opacity.
- Stagger section items by 80–120ms.
- Never put another `transition` utility on a `.reveal` element; put hover effects on a child.
- Hover scale 1.02–1.05, transitions 200–300ms. Image zoom inside cards ≤1.15 over 700ms.
- Do not add reveals to app/dashboard data screens.
- Optional: Lenis smooth scroll (duration 1.2), desktop pointer only, off under reduced motion and on dashboards. Optional landing shader: `@paper-design/shaders-react` GrainGradient, colors `#0B92D0, #ffffff, #0B92D0`, back `#000a0f`, softness .7, intensity .15, noise .5, shape corners; desktop only, paused offscreen, static `.mesh-cyan` otherwise.

## 9. Responsive and accessibility

- Breakpoints: 640 / 768 / 1024 / 1280 / 1536. Test at **390, 820, 1440 and 1920+**.
- Treat 640–1023px as its own layout (2-column grids, drawer nav).
- No horizontal page scroll. Long rows scroll inside themselves or become equal-width.
- Panels cap at 1920px, content at 1440px.
- Tap targets ≥ 44px. Contrast WCAG AA; on dark plates body text is white ≥ 80%, icons white.
- One `<h1>` and one `<main>` per page, alt text, labelled inputs, accessible names on icon buttons, visible indigo focus ring.
- Light theme is the default. Do not add a dark mode unless the project already has one; if it does, keep it working and use `#0b92d0` as its accent.
- Icons: Lucide (or the project's existing line icon set), consistent stroke.

## 10. Do not

- Do not use another primary colour, a second font, square-cornered heroes, or flat grey cards.
- Do not use peach or lilac for text, buttons or UI fills; gradients and charts only.
- Do not mix CTA heights or radii.
- Do not add page loaders, heavy parallax or bouncy animations.
- Do not blur large numbers of elements on mobile.

## 11. Definition of done

- [ ] Project builds; existing tests, lint and type check pass (report any that already failed).
- [ ] No behaviour, route or content change.
- [ ] No leftover old brand colours, fonts or radii (search for the old hex values and report the result).
- [ ] Every page checked at 390, 820 and 1440px: no overflow, no clipped text, header readable over every section. Scroll gradually so reveals trigger.
- [ ] Hover, focus, disabled, loading, empty and error states themed.
- [ ] Reduced motion respected.
- [ ] Final report: files changed, token mapping, before/after screenshots if possible, anything not converted and why.
