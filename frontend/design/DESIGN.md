# AI-SCADA dashboard: design system (Phase 1, second pass)

2026-11-25, branch `redesign/control-room`. Read `PRODUCT.md` and `SHAPE.md` first. The machine-readable source is `tokens.json`; the colour, type and primitive tables below were generated from it, and `npm run tokens` turns the same file into the CSS variables the app uses.

## Why a second pass

The first pass (commit `0b2dcf8`) was reviewed and rejected: "it looks like every other AI generated web". Read against Impeccable's published refuse list it hit most of it: the big-number KPI tile (the "hero-metric template"), a one-sided accent bar on the selected row, the nav item and the Elia badge, Inter named first in the font stack, monospace on every value as a "technical costume", the same bordered rounded card around every panel, pill chips on every value, and the default cool grey of every dark dashboard. All of those are gone. The skills named by the user (`impeccable`, `emil-design-eng`, `animate`, `review-animations`) are enabled on their account but this session could not load them ("Unknown skill"), so the rules below come from the published repository text, not from running the skills: <https://github.com/pbakaus/impeccable> and <https://github.com/emilkowalski/skills>. Starting a new session should load them.

## Direction: drawing sheet

Impeccable sorts a surface into modes. A dashboard is **Operate**: scanability, consistency and the real usage scene outrank expression, and ambition shows "as precision and restraint". So the look does not add decoration; it borrows the conventions of the documents these operators already read, each of which also does a job here:

| Borrowed from | Used for | Why it earns its place |
|---|---|---|
| Engineering drawing sheet | Heavy rule above a region, hairline under its title, no boxed cards; the replay statement set as a **title block** | Panels read as parts of one sheet; the "this is a replay" statement cannot be mistaken for a decoration |
| ISA 5.1 instrument symbols | Origin marks: circle = measured by a sensor, hexagon = computed, square = context, diamond = state; instrument bubbles on the plant drawing | The four origins are told apart by shape (not colour) in a vocabulary plant engineers already know. Shapes are borrowed, the drawing is not a conformant P&ID |
| Chart-recorder paper | The **replay ruler** along the bottom of every view: a time scale with the replay clock, decision marks, and a dashed forecast horizon where nothing measured exists | Puts the replay clock, the decisions and the forecast on one axis; the ticks are a real scale, the only gradient in the system |
| Control-room annunciator | The latest stored decision as a lit window (amber Level 2, red Level 3) or a dark dashed window when nothing is stored | Glanceable, and the dark state says why it is dark (Level 1 is never stored) |
| DIN signage type | Bahnschrift (ships with Windows 10 and 11), engraved condensed capitals for titles and labels, tabular figures for values | Not Inter, not a downloaded font; falls back to DIN Alternate on macOS, then the system UI font |
| Tag list on a drawing | Inspector rows with a dotted leader from label to value | Scans in one line, needs no card |

Colour: neutrals are a tinted grey-green "enamel" (OKLCH hue 150, chroma 0.008 to 0.011), never pure grey; colour is used for alarms (amber, red), data quality (indigo), the forecast (teal) and the flow lines (each also named in text). Light is a darker drawing-paper grey (`#D5DBD6` page) with lighter chart paper, not white cards on grey.

## Where the design lives

The design system is built **in code, not in Figma**. The Figma file *AI-SCADA Redesign* (<https://www.figma.com/design/Mi98b9H89L7zFlAC4FRSSs>) exists and is **empty**: Figma's MCP quota for this account (a View seat on Starter, 20 read-tool calls a month) ran out, and the quota was not worked around. The user chose to design in code on 2026-11-25.

| Piece | Where |
|---|---|
| Source of truth | `design/tokens.json` |
| Generator and drift check | `scripts/build-tokens.mjs`, `npm run tokens` and `npm run tokens:check` |
| Contrast check | `scripts/check-contrast.mjs` (106 pair checks, exits 1 on a miss) |
| Generated CSS variables and TypeScript tokens | `src/design/tokens.css`, `src/design/tokens.generated.ts` (do not edit by hand) |
| Theme handling | `src/design/theme.ts` (remembered choice, then system preference, then dark) |
| Components | `src/design/components.tsx`, `src/design/components.css` |
| Plant Overview prototype, development only | `src/design/Overview.tsx` at `#/design/overview` |
| Specimen gallery, development only | `src/design/Gallery.tsx` at `#/design` |

Both pages are loaded only when `import.meta.env.DEV` is true, so they are not in the production build (the bundle hashes are identical to the commit before the redesign started). In the app the 3D plant is the hero of the overview sheet; the 2D drawing in the prototype is the fallback and the model for the 3D labels.

## Themes

`<html data-theme="dark">` (default) or `"light"`. First load follows `prefers-color-scheme`; the choice is remembered in `localStorage` inside try/catch and the page works without it. Colour tokens are `[dark, light]` aliases of the primitives. Switching theme is instant (no transition): it is rare and animating it would add nothing.

## Colour tokens

| Token | Dark | Light | CSS variable | Use |
|---|---|---|---|---|
| `surface/page` | #101411 | #D5DBD6 | `--color-surface-page` | Sheet background |
| `surface/panel` | #191D1A | #E3E8E3 | `--color-surface-panel` | Title block, rail, inspector |
| `surface/raised` | #242824 | #EDF1EE | `--color-surface-raised` | Hovered rows, selected equipment |
| `surface/inset` | #090C0A | #F5F8F5 | `--color-surface-inset` | Chart paper and drawing area |
| `border/subtle` | #303430 | #BABFBA | `--color-border-subtle` | Hairlines between rows |
| `border/default` | #474C48 | #9DA39E | `--color-border-default` | Rules and outlines |
| `border/strong` | #7F8580 | #626863 | `--color-border-strong` | Heavy rules, stamps, controls (3:1 or better) |
| `border/focus` | #FCFEFD | #101411 | `--color-border-focus` | Keyboard focus ring, 2 px with 2 px offset |
| `text/primary` | #E3E8E3 | #101411 | `--color-text-primary` | Values, titles |
| `text/secondary` | #BABFBA | #303430 | `--color-text-secondary` | Labels, body text |
| `text/muted` | #9DA39E | #474C48 | `--color-text-muted` | Units, timestamps, captions |
| `text/disabled` | #7F8580 | #626863 | `--color-text-disabled` | Disabled controls only, never information |
| `fill/strong` | #D5DBD6 | #303430 | `--color-fill-strong` | Selected rail item, selected toggle |
| `text/on-strong` | #101411 | #F5F8F5 | `--color-text-on-strong` | Text on `fill/strong` |
| `severity/l2-fg` | #F5C452 | #8A5A00 | `--color-severity-l2-fg` | Level 2 (approval required): text and mark |
| `severity/l2-bg` | #3D2C08 | #FCEFC9 | `--color-severity-l2-bg` | Level 2 window background |
| `severity/l2-border` | #D9980F | #8A5A00 | `--color-severity-l2-border` | Level 2 outline |
| `severity/l3-fg` | #F0807A | #9E1F1A | `--color-severity-l3-fg` | Level 3 (human only): text and mark |
| `severity/l3-bg` | #431412 | #FBDADA | `--color-severity-l3-bg` | Level 3 window background |
| `severity/l3-border` | #D7372F | #D7372F | `--color-severity-l3-border` | Level 3 outline |
| `quality/fg` | #AAB4F0 | #3F4BA8 | `--color-quality-fg` | Data-quality badge text: flags, NOT READY |
| `quality/bg` | #1E2354 | #E3E6FB | `--color-quality-bg` | Data-quality badge background |
| `quality/border` | #6C79D8 | #3F4BA8 | `--color-quality-border` | Data-quality badge outline |
| `series/measured` | #E3E8E3 | #101411 | `--color-series-measured` | Measured line, solid |
| `series/forecast` | #7FD3CC | #1B6F69 | `--color-series-forecast` | Forecast lines and derived instruments (horizons differ by dash and marker) |
| `series/residual` | #BABFBA | #474C48 | `--color-series-residual` | Residual bars, zero line at `border/strong` |
| `flow/steam` | #C8533E | #A33A27 | `--color-flow-steam` | Steam lines in the drawing and 3D legend |
| `flow/feedwater` | #B89358 | #76571B | `--color-flow-feedwater` | Feedwater lines |
| `flow/cooling` | #318BB3 | #1C6A8F | `--color-flow-cooling` | Cooling-water lines |
| `flow/coal` | #899394 | #586262 | `--color-flow-coal` | Coal lines |

### Primitives

- **neutral** (`--p-neutral-<step>`): 0 `#FCFEFD`, 25 `#F5F8F5`, 50 `#EDF1EE`, 100 `#E3E8E3`, 200 `#D5DBD6`, 300 `#BABFBA`, 400 `#9DA39E`, 500 `#7F8580`, 600 `#626863`, 700 `#474C48`, 800 `#303430`, 850 `#242824`, 900 `#191D1A`, 950 `#101411`, 975 `#090C0A`
- **amber** (`--p-amber-<step>`): 100 `#FCEFC9`, 300 `#F5C452`, 500 `#D9980F`, 700 `#8A5A00`, 900 `#3D2C08`
- **red** (`--p-red-<step>`): 100 `#FBDADA`, 300 `#F0807A`, 500 `#D7372F`, 700 `#9E1F1A`, 900 `#431412`
- **indigo** (`--p-indigo-<step>`): 100 `#E3E6FB`, 300 `#AAB4F0`, 500 `#6C79D8`, 700 `#3F4BA8`, 900 `#1E2354`
- **teal** (`--p-teal-<step>`): 100 `#D5F1EF`, 300 `#7FD3CC`, 500 `#2FA79E`, 700 `#1B6F69`, 900 `#0E3B38`
- **flow** (`--p-flow-<step>`): steam `#C8533E`, feedwater `#B89358`, cooling `#318BB3`, coal `#899394`, steam-ink `#A33A27`, feedwater-ink `#76571B`, cooling-ink `#1C6A8F`, coal-ink `#586262`

### Contrast

`node scripts/check-contrast.mjs` computes WCAG 2.x ratios for the pairs that are actually used together, in both themes: text tokens on every surface, each severity and quality foreground on its own background, and every line, border, series and flow colour on the surfaces they sit on. **106 pair checks pass; lowest text ratio 5.17:1 (target 4.5), lowest graphic ratio 3.19:1 (target 3).** The light theme needed darker "ink" variants of the four flow colours and a darker quality border; the check found that before anything was drawn.

## Typography

- Sans: `Bahnschrift, "DIN Alternate", "Segoe UI", system-ui, sans-serif`. Mono: `"Cascadia Mono", Consolas, ui-monospace, monospace`. No font is downloaded. Monospace is for raw tag names and run ids only; every number is set in the sans with tabular figures (`font-variant-numeric: tabular-nums`), so columns align without a "technical" mono costume.
- Titles and labels are condensed capitals (`font-stretch: 87.5%`, +0.06em); body text is sentence case at normal width. Minimum size 11 px.
- A bundled face is a later option (needs a download, so it needs approval): a DIN-like face such as Barlow Semi Condensed would make macOS and Linux match Windows.

| Style | Family | Weight | Size / line | Use |
|---|---|---|---|---|
| `readout` | sans | 600 | 28 / 32 tabular | Primary readout value |
| `value-lg` | sans | 600 | 20 / 24 tabular | Annunciator legend, forecast value |
| `value-md` | sans | 500 | 15 / 20 tabular | Inspector and table values |
| `value-sm` | sans | 500 | 12 / 16 tabular | Axis ticks, replay times |
| `tag` | mono | 400 | 12 / 16 | Raw tag names and run ids only |
| `heading-xl` | sans | 600 | 20 / 24 caps +0.06em width 87.5% | View title, set like a drawing title |
| `heading-lg` | sans | 600 | 14 / 20 caps +0.06em width 87.5% | Sheet title |
| `heading-md` | sans | 600 | 12 / 16 caps +0.06em width 87.5% | Block title, table header |
| `body-md` | sans | 400 | 14 / 20 | Body text, reasons |
| `body-sm` | sans | 400 | 12 / 16 | Secondary text, notes |
| `label-md` | sans | 500 | 12 / 16 caps +0.04em width 87.5% | Field and readout labels |
| `chip` | sans | 600 | 11 / 14 caps +0.08em width 87.5% | Origin marks, stamps, lane labels |
| `caption` | sans | 400 | 11 / 14 tabular | Footnotes, units beside values |

## Spacing, radius, elevation, motion

- Spacing (`--space-<name>`): 3xs 2, 2xs 4, xs 6, sm 8, md 12, lg 16, xl 20, 2xl 24, 3xl 32, 4xl 48 px.
- Radius (`--radius-<name>`): none 0, sm 2, md 3, lg 4, full 999 px. Panels, stamps and tags are square (`none`); only the instrument bubbles are round, because that is their shape.
- Elevation: **none**. Separation is by rules and surface step. No shadows, glow, blur, gradient text or one-sided accent bars.
- Motion follows a frequency gate (from Emil Kowalski's skill): anything seen dozens of times a day does not animate. So: values that update every tick, rail navigation, row hover and keyboard actions are instant. Only two things move: a button press (`scale(0.97)`, 160 ms, `cubic-bezier(0.23, 1, 0.32, 1)`) and a decision window lighting up when a new stored decision arrives (240 ms fade from 0.4 to 1 opacity). Hover styles sit behind `@media (hover: hover) and (pointer: fine)`. No `transition: all`. Under `prefers-reduced-motion` both are removed and the lit state is shown by the static colour and mark.

## Marks that carry meaning without colour

| Element | Rule |
|---|---|
| Origin MEASURED | Filled circle, word `MEASURED` in primary text |
| Origin DERIVED | Hexagon outline, word `DERIVED` with a dashed underline (the dash the forecast lines use); links to its run |
| Origin CONTEXT | Hollow square, word in muted text |
| Origin STATUS | Filled diamond, word in secondary text |
| Origin SIMULATED | Circle crossed by a line, word `SIMULATED` in secondary text; every value of the simulated plant |
| Source stamp | Solid frame = Layer 2 replay, dashed = Layer 1 lab node, double = Elia fleet, dotted = simulated plant |
| Decision level 2 | Triangle, amber window, text `LEVEL 2 · APPROVAL REQUIRED` |
| Decision level 3 | Octagon, red window with a 2 px border, text `LEVEL 3 · HUMAN ONLY` |
| Data-quality badge | Indigo, rectangular, small `i` mark, plain-language text; never the shape of a severity mark |
| NOT READY / READY | Indigo rectangle; NOT READY is dashed; READY is never green |
| Not connected | Dashed outline, muted text, `NOT CONNECTED` and the reason |
| Disabled action | Faint text, `aria-disabled="true"`, still focusable so a keyboard user can read why, and it does nothing when activated; the line `Not connected: no write route` sits beside the four |
| Plant drawing | Round bubble = sensor reading, hexagon = computed, dashed bubble = no source in the 600 MW data; flow lines are coloured and also named in text |
| Chart series | Measured: solid 2 px. Forecast: 2 min thin, 10 min dashed, 30 min dotted. Residual: neutral bars on a zero line |

## Components (16 plus two)

| Component | Notes |
|---|---|
| Origin mark (`OriginChip`) | Shape plus word, no pill, no fill |
| Source stamp (`SourceBadge`) | Three line styles |
| Connection tag (`ConnectionPill`) | Square; online, updating, idle, unknown and not connected (both dashed), checking |
| Title block (`ReplayBanner`) | Mode, the banner sentence from `/contract/banner`, optional fields (replay clock, run), a slot for the theme toggle |
| Readiness, Severity, Quality marks | Rectangular legends |
| Not connected, Disabled action | As above |
| Readout (`Readout`) | A ruled row: label and replay time left, value right, an optional analog scale; replaces the KPI tile |
| Sheet (`Sheet`) | Titled region closed by a heavy rule; replaces the card |
| Chart frame | Chart paper with a heavy rule above |
| Decision row, header | Selected row outlined all round |
| Annunciator (`DecisionCard`) | Lit or dark window plus four disabled actions |
| Nav rail item, lane label | Seven line icons; active item inverted |
| Theme toggle | Segmented, press feedback |
| Inspector block and row | Ruled, dotted leaders |
| **Replay ruler** (new) | Scale, replay clock, decision marks, dashed forecast horizon |
| **Plant drawing** | 2D line drawing with instrument bubbles; the fallback when 3D is off or unavailable |
| **Plant 3D** | The hero of the overview. Neutral steel, fluid colours (steam, feedwater, cooling) and the selection outline read from the theme tokens; labels are page elements pinned over the scene; names only, never a value; legend "Animation is illustrative, not measured". Loaded on demand; falls back to the drawing |

A component that has no data for a state shows **Not connected** in place of the value, never an empty box and never a sample number.

## Not yet checked

Phases 2 to 4 were run only against a local synthetic mock of the API, never the real API or database. Phase 4 audited every view, both themes and both desktop sizes in a desktop browser. There are no frontend tests and no screen-reader pass. The 3D scene keeps its original animated boiler flames (orange), the one saturated colour in it that is not a fluid line; the animation is illustrative and the legend says so. Bahnschrift is what the author's Windows machine renders; other systems fall back as described.
