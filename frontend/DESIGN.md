# AI-SCADA frontend: design system for the redesign

Status: **draft, 2026-11-26. Used by every view: the global tokens in `design/tokens.json` carry these values, every page shares the top bar in `src/app/TopBar.tsx`, and light is the default theme.**
It replaces the "drawing sheet" direction, which is currently implemented in `src/design/tokens.css`.

## Where it comes from

The reference is SimScale's product page for its cloud-native simulation product
(simscale.com/product/cloud-native-simulation).

- Values were measured on 2026-11-26 from the live page's computed styles, at a 1440 × 900 viewport.
- Values marked **(measured)** are taken from that page.
- Values marked **(ours)** are chosen for AI-SCADA. Usually that's because the reference is a marketing page and this is a working dashboard.
- The aim is to borrow the reference's calm and restraint, not to copy its look. This project has no SimScale logo, illustrations, copy or brand gradient.

## What the reference gets right

- **One typeface, one weight, size does the work.** Every heading is Geist at weight 400. There is no bold.
- **Big, quiet headings** with slightly negative letter-spacing.
- **Almost no colour.** Off-white bands and dark navy text, with one dark band for emphasis. The brand blue appears only on a handful of elements.
- **Pill buttons**: one dark primary button and one light grey secondary.
- **Wide, regular section spacing** and a plain grid with 24 px gaps.

---

## 1. Typography

### Font pairing

| Role | Font | Why |
|---|---|---|
| Everything you read: headings, body, labels, buttons | **Geist** (measured: the only family the page loads, weights 100–900) | Neutral and modern, with clear shapes at small sizes |
| Numbers that change: readings, setpoints, clocks, ids | **Geist Mono** (ours) | Same design family. Fixed-width digits stop values jumping as they update. |

- **Licence and loading:** both fonts are SIL OFL. Load them from npm (`geist` or `@fontsource/geist` plus `@fontsource/geist-mono`), so the dashboard works offline.
- **Fallback stack:** `Geist, system-ui, "Segoe UI", Roboto, sans-serif` and `"Geist Mono", ui-monospace, Consolas, monospace`.
- **Numbers:** always set `font-variant-numeric: tabular-nums`. That also covers any number written in Geist rather than Geist Mono.

### Weights

- **400** for all headings and body text, as in the reference.
- **500** only for one thing: the main value in a readout (for example "439.8 MW") and the primary button label.
- **No 600/700.** A heading stands out by size, not by weight.

### Scale

Ratio ≈ 1.4. The reference's own steps at 1440 px are 62 / 43 / 35 / 22 / 15.4 px (measured).

The dashboard is denser than a landing page, so it uses one step lower for each level. Desktop values are listed first; the clamp() column shows how each size shrinks on small screens.

| Token | Size / line height | Tracking | Use |
|---|---|---|---|
| `display` | 56 / 1.1 · `clamp(36px, 4.2vw, 62px)` | **−0.02em** | One per page at most: the welcome headline |
| `h1` | 40 / 1.15 · `clamp(28px, 3vw, 43px)` | **−0.02em** | Page title ("Plant", "Machine health") |
| `h2` | 28 / 1.2 | −0.02em | Section title |
| `h3` | 20 / 1.3 | −0.015em | Panel title, machine name |
| `lead` | 20 / 1.4 | −0.01em | The one plain-language sentence under a page title |
| `body` | 15 / 1.5 (measured 15.4 / 23) | 0 | Running text |
| `small` | 13 / 1.45 | 0 | Notes, captions, timestamps |
| `value-xl` | Geist Mono 40 / 1.1, weight 500 | −0.02em | The headline reading on a page |
| `value` | Geist Mono 20 / 1.2, weight 500 | −0.01em | Readings in lists and panels |
| `value-sm` | Geist Mono 13 / 1.4 | 0 | Times and ids in tables |

### Rules

- **Tracking:**
  - From 20 px up, tracking is negative: −0.02em, which is what the reference uses on every heading (−1.24 px at 62 px, −0.86 px at 43 px).
  - Body text uses 0.
  - Never use positive tracking.
- **No uppercase labels.** Labels are sentence case at `small` or `body` size. The old "UNIT STATE", "SIMULATED" and "MEASURED" chips in uppercase are retired.
- **Line length:** 60–75 characters, so a text block is at most 640 px wide (measured: 641 px).

---

## 2. Colour system

There is **one** neutral background, **one** surface, **one** accent, and a muted ink ladder. Status colours exist only to report an abnormal state (see below). There are no gradients.

### Light theme (the default)

| Role | Token | Value | Source |
|---|---|---|---|
| Neutral background | `--bg` | `#F7F7F7` | measured |
| Surface (panels, the top bar, table headers) | `--surface` | `#FFFFFF` | ours. The reference's band colour `#F2F2F3` has too little contrast against the background for panels that hold controls. |
| Line (dividers, panel edges, inputs) | `--line` | `#DFDFE2` | measured (also the secondary button fill) |
| Primary accent | `--accent` | `#0E63FE` | measured. Contrast is 4.6:1 on `--bg` and 4.9:1 on `--surface`, so it passes for text. |
| Ink 1, primary text and the primary button | `--ink` | `#070A27` | measured |
| Ink 2, secondary text | `--ink-2` | `#45475D` | measured, 8.5:1 |
| Ink 3, captions and units | `--ink-3` | `#6A6C7D` | measured, 4.8:1 |
| Ink 4, disabled and placeholders | `--ink-4` | `#9798A4` | measured, 2.7:1. **Never for text that matters.** |

### Dark theme

The roles stay the same; only the values change. Since 2026-11-29 the dark theme follows a dark desktop reference the user supplied: neutral near-black with no blue tint, the page darkest, panels one step lighter, each panel lit along its top edge with a deep soft shadow (`--float-shadow`), a faint glow at the top of the page, and a blurred top bar. Depth comes from light and shadow, not from hue. The light theme is unchanged.

| Role | Value | Source |
|---|---|---|
| `--bg` | `#0B0B0C` | the dark desktop reference |
| `--surface` | `#18181A` | the reference's windows |
| `--line` | `#2E2E32` | ours |
| `--accent` | `#0E63FE` for fills and lines; `#4D8BFF` for accent text | ours. The second value is 6.0:1 on `--bg`; `#0E63FE` would only reach 3.9:1. |
| `--ink` | `#F5F5F6` | ours |
| `--ink-2` | `#C4C4C8` | ours |
| `--ink-3` | `#9C9CA2` | ours |
| `--ink-4` | `#6E6E74` | ours |

### What the accent is for

- **Use it for:** a link, the selected tab or nav item, the focus ring, the playhead, and the one series being looked at in a chart.
- **Don't use it for:**
  - backgrounds of big areas;
  - headings;
  - "decoration";
  - more than one element per panel that shouts.

### Status colours: signal only, never decoration (ours)

The model is the high-performance HMI approach (ISA-101): **a normal plant looks grey**, and colour appears only when something needs a person.

| State | Token | Light | Dark | How it is used |
|---|---|---|---|---|
| Normal | none | `--ink` / `--ink-3` | same | No colour, no green "OK" badge |
| Warning (advice, wearing machine) | `--warn` | `#B54708` text on `#FEF0C7` | `#FDB022` on `#2A1F05` | A small marker plus words. Never a filled card. |
| Alarm or trip | `--alarm` | `#B42318` text on `#FEE4E2` | `#F97066` on `#2D0A0A` | Same, plus the alarm list |

Every status colour must come with words or a shape, never colour alone. The pairs above were checked by hand on 2026-11-26: warn 4.8:1 and alarm 5.5:1 in light, 8.8:1 and 6.5:1 in dark. They are tokens now and `npm run tokens:contrast` checks them.

Charts use `--ink-2` for measured values, `--accent` for the selected series and a dashed `--ink-3` line for forecasts. There is no categorical rainbow.

---

## 3. Spacing and layout

### Base unit: 4 px

The steps are `4 · 8 · 12 · 16 · 24 · 32 · 48 · 64 · 96`, named `--s-1` to `--s-9`.

- 24 px is the main gap: the measured grid gap between columns and cards.
- 40 px (≈ the measured 37.5 px) is the space between stacked blocks inside a section. On the scale that is `--s-7`, 48 px; inside dense panels use 32 px.

### Container

| | Value | Source |
|---|---|---|
| Page max width | **1600 px**, centred | measured |
| Side padding | `clamp(16px, 8vw, 116px)` (116 px at 1440) | measured |
| Text measure | 640 px | measured |
| Working views (plant, controls, trends) | Full width with 24 px side padding. A control room uses the whole screen. | ours |

### Section rhythm

- **Between sections:** `clamp(48px, 6.75vw, 96px)` top and bottom. The reference measures 97 px at 1440.
- **Inside a working view:** sections are separated by 48 px of space and one `--line` rule. They are not boxed.
- **Bands:** a full-width band changes background (`--bg` to `--surface`, or to the dark `--ink` band) to mark a new part of a page. It replaces the box around a section.

### Grid

- **12 columns with a 24 px gutter.** The reference measures a 24 px gap, with 2-up (6 + 6) and 3-up (4 + 4 + 4) layouts.
- **Plant view:** the picture spans 8 columns and the details panel 4. The panel can be hidden; then the picture takes all 12.
- **Readings:** a row of up to 4 key numbers (3 columns each). More than 4 go in a list, not a grid.
- **Breakpoints:**
  - ≥ 1280: full grid.
  - 768–1279: 8 columns; the details panel goes under the picture.
  - < 768: 1 column, with 16 px side padding and no sideways scroll.

### Shape

| Element | Radius | Source |
|---|---|---|
| Buttons, status pills, segmented controls | **999 px** (pill) | measured |
| Panels and media frames | 12 px | measured |
| Inputs, menus | 8 px | measured |
| Small tags | 6 px | measured |

- Buttons: the primary button is `--ink` filled with `--bg` text; the secondary is `--line` filled with `--ink` text (both measured).
- Height is 40 px, or 32 px in dense tool bars. Padding is 12 × 24 px.

### Elevation

There are no shadows on panels or cards. Separation comes from surface against background and a 1 px `--line`. Only layers that float above the page get one shadow: `0 8px 24px rgba(7,10,39,0.12)` (measured on the reference's floating elements). That means menus, popovers and dialogs.

---

## 4. Anti-patterns to avoid

1. **No cards inside cards.**
   - A panel holds rows, divided by `--line`.
   - If a part of a panel needs its own box, it is a new section, not a nested card.
   - Today's overview breaks this: decision card → inspector block → row.
2. **No generic 3-column icon grids.**
   - No "icon + title + two lines" features in a row of three.
   - A 3-up grid is allowed only for real data of the same kind, such as three readings or three machines.
3. **No heavy drop shadows.**
   - Panels get none.
   - Floating layers get one soft shadow, defined above.
   - No inner shadows, no glow, no coloured shadows.
4. **No rainbow gradients**, including the reference's orange-to-cyan hero gradient. No gradient text and no gradient buttons.
5. **One disclaimer, said once.** "Simulated plant, not real data" appears once per page, in the top bar. It is not a stamp, a chip and a note on every value. (The old overview had 24 origin tags, and the simulated pages up to 14 "SIMULATED" marks.)
6. **No jargon on the main screens.** Run ids, hashes, RMSE, AUC, "Layer 2", "residual" and "lineage" live only in the Research section. Main screens say what it means: "The turbine is wearing faster than usual."
7. **No dead ends.**
   - No button that can never be pressed: remove it.
   - No empty "NOT CONNECTED" box on a main screen. If a value doesn't exist, the row isn't shown, and a footnote says why once.
8. **No repeated blocks.** The unit status strip and the operator name appear once, in the shell, not on every page.
9. **No uppercase tracked micro-labels** and no bold headings (see §1).
10. **No colour used to mean "fine".** Normal is grey; colour means a person should look.
11. **No icon-only navigation.** Every nav item has a word next to its icon.

---

## Open before building

- **Main audience: decided 2026-11-26, a demo visitor.** The front page is an explainer with the live plant underneath.
- **Fonts.** Adding `@fontsource/geist` and `@fontsource/geist-mono` is a new dependency in `package.json`.
- **Token checks.** `tokens:check` and `tokens:contrast` will need the new token set before any view is changed.
