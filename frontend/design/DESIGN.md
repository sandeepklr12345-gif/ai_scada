# AI-SCADA dashboard: design system (Phase 1)

2026-11-25, branch `redesign/control-room`. Read `PRODUCT.md` and `SHAPE.md` first. The machine-readable source is `tokens.json`; the tables below are generated from it, and `npm run tokens` turns the same file into the CSS variables the app uses.

## Where the design lives

The design system is built **in code, not in Figma**. The Figma file **AI-SCADA Redesign** (<https://www.figma.com/design/Mi98b9H89L7zFlAC4FRSSs>) exists and is **empty**. Figma's MCP quota for this account (a View seat on a Starter plan: 20 read-tool calls a month, per Figma's rate-limit page) ran out after the first calls, and the quota was not worked around. The user chose to design in code on 2026-11-25, which replaces the Figma-first plan of the redesign prompt; the empty file stays unused. Two Figma facts, kept in case the file is used later: the Starter plan allows one mode per variable collection, so a Dark/Light switch would need two colour collections with the same names.

What exists, all under `frontend/`:

| Piece | Where |
|---|---|
| Source of truth | `design/tokens.json` |
| Generator and drift check | `scripts/build-tokens.mjs`, run as `npm run tokens` and `npm run tokens:check` |
| Generated CSS variables and TypeScript tokens | `src/design/tokens.css`, `src/design/tokens.generated.ts` (do not edit by hand) |
| Theme handling | `src/design/theme.ts` (remembered choice, then system preference, then dark) |
| Presentational components | `src/design/components.tsx`, `src/design/components.css` |
| Review page, development only | `src/design/Gallery.tsx` at `#/design`; it is not in the production build (bundle hashes identical to the commit before it) |

The page you review is the gallery, in both themes, at 1920 by 1080 and 1366 by 768.

## Principles carried into the tokens

Grey by default; colour only for abnormal states, on one severity scale (amber for Level 2, red for Level 3); data-quality states use a separate indigo palette so they never read as alarms; the series palette (teal) is used only inside charts; nothing relies on colour alone (every colour is paired with a shape, a dash pattern or text); no gradients, glow, blur or shadow; Level 1 (automatic) has no colour because it is never stored and is the normal state.

## Themes

`<html data-theme="dark">` (default) or `"light"`. First load follows `prefers-color-scheme`; the choice is remembered in `localStorage` inside try/catch and the page works without it. The colour tokens are `[dark, light]` aliases of the primitives. Dark is a dim control-room look; light is the classic ISA-101 light grey.

## Colour tokens

| Token | Dark | Light | CSS variable | Use |
|---|---|---|---|---|
| `surface/page` | #14181B | #E7EAEC | `--color-surface-page` | App background behind panels |
| `surface/panel` | #1D2327 | #F3F5F6 | `--color-surface-panel` | Panels, cards, navigation rail |
| `surface/raised` | #262D32 | #FFFFFF | `--color-surface-raised` | Hovered rows, inputs, popovers |
| `surface/inset` | #0F1316 | #FFFFFF | `--color-surface-inset` | Chart plot areas, tag browser |
| `border/subtle` | #2F373D | #D3D8DB | `--color-border-subtle` | Dividers inside a panel |
| `border/default` | #434C53 | #B9C0C5 | `--color-border-default` | Panel and card outlines |
| `border/strong` | #78828A | #78828A | `--color-border-strong` | Chip and control outlines (3:1 or better) |
| `border/focus` | #FFFFFF | #14181B | `--color-border-focus` | Keyboard focus ring, 2 px with 2 px offset |
| `text/primary` | #E7EAEC | #14181B | `--color-text-primary` | Values, titles |
| `text/secondary` | #B9C0C5 | #434C53 | `--color-text-secondary` | Labels, body text |
| `text/muted` | #98A1A8 | #5C666E | `--color-text-muted` | Units, timestamps, captions |
| `text/disabled` | #78828A | #78828A | `--color-text-disabled` | Disabled controls only, never information |
| `fill/strong` | #D3D8DB | #2F373D | `--color-fill-strong` | MEASURED chip fill, selected rail item |
| `text/on-strong` | #14181B | #FFFFFF | `--color-text-on-strong` | Text on `fill/strong` |
| `severity/l2-fg` | #F5C452 | #8A5A00 | `--color-severity-l2-fg` | Level 2 (approval required): text and icon |
| `severity/l2-bg` | #3D2C08 | #FCEFC9 | `--color-severity-l2-bg` | Level 2 background |
| `severity/l2-border` | #D9980F | #8A5A00 | `--color-severity-l2-border` | Level 2 outline |
| `severity/l3-fg` | #F0807A | #9E1F1A | `--color-severity-l3-fg` | Level 3 (human only): text and icon |
| `severity/l3-bg` | #431412 | #FBDADA | `--color-severity-l3-bg` | Level 3 background |
| `severity/l3-border` | #D7372F | #D7372F | `--color-severity-l3-border` | Level 3 outline |
| `quality/fg` | #AAB4F0 | #3F4BA8 | `--color-quality-fg` | Data-quality badge text: flags, NOT READY, Not connected |
| `quality/bg` | #1E2354 | #E3E6FB | `--color-quality-bg` | Data-quality badge background |
| `quality/border` | #6C79D8 | #6C79D8 | `--color-quality-border` | Data-quality badge outline |
| `series/measured` | #E7EAEC | #14181B | `--color-series-measured` | Measured line, solid |
| `series/forecast` | #7FD3CC | #1B6F69 | `--color-series-forecast` | Forecast lines (horizons differ by dash and marker) |
| `series/residual` | #B9C0C5 | #5C666E | `--color-series-residual` | Residual (measured minus forecast), zero line at `border/strong` |
| `flow/steam` | #C8533E | #C8533E | `--color-flow-steam` | 3D legend only: steam |
| `flow/feedwater` | #B89358 | #B89358 | `--color-flow-feedwater` | 3D legend only: feedwater |
| `flow/cooling` | #318BB3 | #318BB3 | `--color-flow-cooling` | 3D legend only: cooling water |
| `flow/coal` | #899394 | #899394 | `--color-flow-coal` | 3D legend only: coal |

### Primitives

- **neutral** (`--p-neutral-<step>`): 0 `#FFFFFF`, 50 `#F3F5F6`, 100 `#E7EAEC`, 200 `#D3D8DB`, 300 `#B9C0C5`, 400 `#98A1A8`, 500 `#78828A`, 600 `#5C666E`, 700 `#434C53`, 800 `#2F373D`, 850 `#262D32`, 900 `#1D2327`, 950 `#14181B`, 975 `#0F1316`
- **amber** (`--p-amber-<step>`): 100 `#FCEFC9`, 300 `#F5C452`, 500 `#D9980F`, 700 `#8A5A00`, 900 `#3D2C08`
- **red** (`--p-red-<step>`): 100 `#FBDADA`, 300 `#F0807A`, 500 `#D7372F`, 700 `#9E1F1A`, 900 `#431412`
- **indigo** (`--p-indigo-<step>`): 100 `#E3E6FB`, 300 `#AAB4F0`, 500 `#6C79D8`, 700 `#3F4BA8`, 900 `#1E2354`
- **teal** (`--p-teal-<step>`): 100 `#D5F1EF`, 300 `#7FD3CC`, 500 `#2FA79E`, 700 `#1B6F69`, 900 `#0E3B38`
- **flow** (`--p-flow-<step>`): steam `#C8533E`, feedwater `#B89358`, cooling `#318BB3`, coal `#899394`

### Contrast (computed, WCAG 2.x relative luminance)

88 pairs checked in both themes: every text token on every surface, each severity and quality foreground on its own background, and every line, border and focus token on the panel and plot surfaces. **Lowest text ratio 4.85:1 (target 4.5), lowest graphic ratio 3.39:1 (target 3).** Primary text on a panel is 13.1:1 in dark and 16.3:1 in light; muted text on a panel is 6.1:1 and 5.4:1. Two values were corrected by this check before anything was built: the light Level 2 border (now amber 700) and the three forecast colours (now one colour, told apart by dash and marker).

## Typography

- Sans: `Inter, system-ui, "Segoe UI", sans-serif`. Values and times: `"Cascadia Mono", Consolas, ui-monospace, monospace`. No font is downloaded. Inter is used if installed, otherwise the system UI font. Values use the system monospace, which has tabular digits by nature; Figma approximates it with Roboto Mono.
- Tabular alignment comes from the monospace face and from `font-variant-numeric: tabular-nums` on any sans number. Minimum size 11 px. Units sit beside values in `caption`.

| Style | Family | Weight | Size / line | Use |
|---|---|---|---|---|
| `kpi` | mono | 600 | 28 / 32 | KPI tile value |
| `value-lg` | mono | 500 | 20 / 24 | Forecast card value, latest decision level |
| `value-md` | mono | 500 | 14 / 20 | Inspector and table values |
| `value-sm` | mono | 400 | 12 / 16 | Axis ticks, timestamps, tag ids |
| `heading-xl` | sans | 600 | 20 / 28 | View title |
| `heading-lg` | sans | 600 | 16 / 24 | Panel title |
| `heading-md` | sans | 600 | 14 / 20 | Block title, table header |
| `body-md` | sans | 400 | 14 / 20 | Body text, reasons |
| `body-sm` | sans | 400 | 12 / 16 | Secondary text, notes |
| `label-md` | sans | 500 | 12 / 16 | Field and tile labels |
| `chip` | sans | 600 | 11 / 14 caps, +0.06em | Origin chip, badges, lane labels |
| `caption` | sans | 400 | 11 / 14 | Footnotes, units beside values |

## Spacing, radius, elevation, motion

- Spacing (`--space-<name>`): 3xs 2, 2xs 4, xs 6, sm 8, md 12, lg 16, xl 20, 2xl 24, 3xl 32, 4xl 48 px.
- Radius (`--radius-<name>`): none 0, sm 2, md 4, lg 6, full 999 px. Panels use `md`; chips use `sm`; pills use `full`.
- Elevation: **none**. Separation is by surface step and border only. No shadows, no glow.
- Motion: fast 120 ms (value update highlight), base 200 ms (state change, theme change), slow 240 ms (decision event arrival); easing `cubic-bezier(0.2, 0, 0, 1)`. All motion is off under prefers-reduced-motion; state is then shown by a static marker.

## Marks that carry meaning without colour

| Element | Rule |
|---|---|
| Origin chip MEASURED | Solid `fill/strong` fill, square glyph, text `MEASURED` |
| Origin chip DERIVED | No fill, **dashed** `border/strong` outline, diamond glyph, text `DERIVED`; links to its run |
| Origin chip CONTEXT | No fill, no outline, hollow-circle glyph, `text/muted`, text `CONTEXT` |
| Origin chip STATUS | No fill, solid `border/strong` outline, filled-circle glyph, text `STATUS` |
| Decision level 2 | Triangle glyph, amber, text `LEVEL 2 · APPROVAL REQUIRED` |
| Decision level 3 | Octagon glyph, red, text `LEVEL 3 · HUMAN ONLY` |
| Data-quality badge | Indigo, rectangular, small `i` glyph, plain-language text; never the same shape as a severity badge |
| NOT READY / READY | Indigo outlined chip with text; READY is never green |
| Not connected | Dashed `border/default` outline, `text/muted`, text `NOT CONNECTED` and the reason on a second line |
| Disabled action | `surface/raised` fill, `text/disabled`, text plus `Not connected: no write route`; `aria-disabled="true"`, still focusable so a keyboard user can read why, and it does nothing when activated |
| Chart series | Measured: solid 2 px. Forecast: 2 min solid thin with circle markers; 10 min dashed 6/3 with square markers; 30 min dotted 2/3 with diamond markers. Residual: neutral line or bars with a zero line. Gridlines `border/subtle`. No fills under lines |

## Components to build (Phase 1 inventory)

| Component | Variants and properties | Tokens bound |
|---|---|---|
| Origin Chip | Origin = MEASURED, DERIVED, CONTEXT, STATUS | fill/strong, text/on-strong, border/strong, text/muted, chip type style |
| Source Badge | Source = Layer 2 replay, Layer 1 lab node, Elia fleet | surface/raised, border/strong, text/secondary |
| Connection Pill | State = Online, Not connected, Checking; Label text (API, DB, MQTT) | border/strong, text/secondary, quality/* |
| Replay Banner | Text from `/contract/banner` | surface/raised, border/strong, text/primary |
| Readiness Chip | State = READY, NOT READY | quality/* |
| Severity Badge | Level = 2, 3 (1 shown as neutral text only) | severity/l2-*, severity/l3-* |
| Quality Badge | Text property | quality/* |
| Not-connected Placeholder | Reason text | border/default, text/muted |
| Disabled Action Button | Label text | surface/raised, text/disabled, border/subtle |
| KPI Tile | State = Normal, Not connected; Label, Value, Unit, Time; nested Origin Chip | surface/panel, border/default, kpi type style |
| Chart Frame | Kind = Trend, Residual; State = Data, Not connected; legend with chips | surface/inset, border/subtle, series/* |
| Decision Log Row | Level = 2, 3; State = Default, Selected; Tag, Value vs limit, Acknowledged = Not connected | surface/panel, surface/raised, severity/* |
| Decision Card | Level = 2, 3; includes disabled Acknowledge, Approve, Reject, Override | surface/panel, severity/*, text/* |
| Nav Rail Item | State = Default, Active; Width = Expanded, Icon only; Glyph = one of seven line icons (plant, forecast, alarms, cards, live, outage, lineage); plus Lane Label | surface/panel, fill/strong, text/* |
| Theme Toggle | Theme = Dark, Light | border/strong, fill/strong |
| Inspector Row and Block | Block = Measured, Derived, Residual, Lineage; Row has label, value, unit, chip | surface/panel, border/subtle, value type styles |

A component that has no data for a state shows the **Not-connected Placeholder** in place of the value, never an empty box and never a sample number.
