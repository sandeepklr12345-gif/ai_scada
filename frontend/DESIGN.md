# AI-SCADA frontend design system

The Explorer and Operator workspace uses one neutral palette across live simulation and historical research. Light is the default. Respect a saved theme and keep the application usable when storage is unavailable. The source of truth is `design/tokens.json`. Generated tokens supply the shared primitives and the short aliases in `src/home/home.css`.

## 1. Typography

### Font pairing

| Role | Font | Why |
|---|---|---|
| Everything you read: headings, body, labels, buttons | **Geist** | Neutral and modern, with clear shapes at small sizes |
| Numbers that change: readings, setpoints, clocks, ids | **Geist Mono** (ours) | Same design family. Fixed-width digits stop values jumping as they update. |

- **Licence and loading:** both fonts are SIL OFL. Load them from npm (`geist` or `@fontsource/geist` plus `@fontsource/geist-mono`), so the dashboard works offline.
- **Fallback stack:** `Geist, system-ui, "Segoe UI", Roboto, sans-serif` and `"Geist Mono", ui-monospace, Consolas, monospace`.
- **Numbers:** always set `font-variant-numeric: tabular-nums`. That also covers any number written in Geist rather than Geist Mono.

### Weights

- **400** for all headings and body text, across all views.
- **500** only for one thing: the main value in a readout (for example "439.8 MW") and the primary button label.
- **No 600/700.** A heading stands out by size, not by weight.

### Scale

Use the bundled type scale. Dense operator screens may use the smaller sizes below.

| Token | Size / line height | Tracking | Use |
|---|---|---|---|
| `display` | 56 / 1.1 · `clamp(36px, 4.2vw, 62px)` | **−0.02em** | One per page at most: the welcome headline |
| `h1` | 40 / 1.15 · `clamp(28px, 3vw, 43px)` | **−0.02em** | Page title ("Plant", "Machine health") |
| `h2` | 28 / 1.2 | −0.02em | Section title |
| `h3` | 20 / 1.3 | −0.015em | Panel title, machine name |
| `lead` | 20 / 1.4 | −0.01em | The one plain-language sentence under a page title |
| `body` | 15 / 1.5 (measured 15.4 / 23) | 0 | Running text |
| `small` | 13 / 1.45 | 0 | Notes, captions, timestamps |
| `value-xl` | Geist Mono 28 / 34, weight 500 | −0.02em | Workspace headline readings |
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

## 2. Colour and motion

| Role | Light | Dark |
| --- | --- | --- |
| Canvas | #FAFAFA | #0A0B0D |
| Panel | #FFFFFF | #121417 |
| Subtle surface | #F2F3F5 | #1A1D22 |
| Hairline | #E4E6EA | #242830 |
| Primary text and action | #111317 | #EDEDEF |
| Secondary text and functional edge | #5C6370 | #8E96A4 |
| Text on primary | #FFFFFF | #111317 |
| Focus, links and interactive markers | #2B59C3 | #7BA6FF |

Use hairlines for layout. Where an edge is the only indication of an editable field, use `--color-border-control`. Keyboard focus uses a visible, immediate outline. Pair neutral quality text with a clear reason for stale or unavailable data. Reserve amber for warnings and red for critical conditions and emergency actions. Preserve their labels and severity-specific foreground, background and border roles in both themes. Never style a missing reading as normal or replace it with zero.

Use labelled process flows and distinct line styles or markers to separate measured and forecast values. Keep alarm changes and numbers instantaneous. Button borders can transition for 120 ms. Drawers and dialogs use 200 ms with `cubic-bezier(0.22, 1, 0.36, 1)`. Reserve 380 ms for explicitly requested camera focus. Reduced motion sets all durations to zero. Never animate keyboard focus or scale a button on press.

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
| Panels and media frames | 10 px | shared large radius |
| Inputs, menus | 8 px | measured |
| Small tags | 6 px | measured |

Use separate rounded buttons with a 5 px gap for grouped options. Selected options use the solid primary action and inverse text. Keep the selected fill on hover. The plant selector reads **3D / Drawing / List** with 44 px targets. Dense toolbars may use smaller controls on desktop. Use named circular close buttons.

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
   - Keep fixed readings visible when unavailable and give a short reason in place of the number.
8. **No repeated blocks.** The unit status strip and the operator name appear once, in the shell, not on every page.
9. **No uppercase tracked micro-labels** and no bold headings (see §1).
10. **No colour used to mean "fine".** Normal is grey; colour means a person should look.
11. **No icon-only navigation.** Every nav item has a word next to its icon.

---

## Checks

Regenerate with `npm run tokens` after editing the source. Run `npm run tokens:check`, `npm run tokens:contrast` and `npm test` before review. Verify the application in both themes and with reduced motion. Keep the gallery development-only.
