# Frontend migration | Release sequence

[Product and interaction specification](FRONTEND_MASTER.md) · [Gallery entry](../frontend/src/design/Gallery.tsx)

**Scope of this design branch.** Stage 0 is a reviewable mockup. Stages 1–8 are proposed production work. Keep the current product and protected main branch available throughout. Use one reviewed change per stage or split a large stage into smaller pull requests. Re-evaluate the stage before moving on. Fix a failing gate in the same stage.

## Run the browser mockup

From a checkout of the design branch, with the project's Node version and dependencies available, run the following in the repository root.

```sh
cd frontend
npm ci
npm run dev -- --host 127.0.0.1
```

Open [the workspace gallery](http://127.0.0.1:5173/#/design/workspace) on the port Vite prints. The original [component catalogue](http://127.0.0.1:5173/#/design) includes a link to the workspace. Use the development server. The production entry excludes the gallery.

This gallery uses the project's real plant scene, drawing, equipment names and bundled typefaces. All readings, advice, event states and thresholds are illustrative fixtures. The preview selector acts only on local UI state. Audio controls demonstrate visual state silently. Expand plant is a layout preview. Theme uses the gallery's existing saved preference. The rest resets on reload. No backend, external assistant, login or private workbook is needed.

| Try | Expected in the gallery |
| --- | --- |
| Start tour, Next through seven steps, Previous and Exit | Inline navigation, no forced camera movement. Check each explanation. |
| Select an item in List, switch to Drawing or 3D | The same equipment is identified. Close inspector returns to the overview. |
| Choose Stale meter, then Inspect transformer | A reason replaces net export and meter difference. Modelled grid losses remain labelled independently. |
| Choose Critical, turn Sound on, Silence, Investigate, Preview acknowledgement | Visual state persists. Silence and acknowledgement are separate. No audio is emitted or command sent. |
| Switch Operator and Dark theme | No inline glossary icon. Controls appears in navigation. No permission change. |
| Resize while the desktop sidebar is open | The drawer closes at the compact breakpoint. All four readings remain accessible. |

The preview tests hierarchy, type, motion timing and interaction language. The live alarm lifecycle, camera travel, landscaping, collision-aware labels, full replay engine, complete glossary, native fullscreen, chart tooling and question matcher are future stages. The mockup is intentionally not a second dashboard implementation.

## Architectural boundaries

| Existing surface | Change in place | Ownership |
| --- | --- | --- |
| `src/main.tsx`, `design/Gallery.tsx` | Keep the development-only import. Discard sample styles as production primitives replace them. | No design fixtures in the production bundle. |
| `App.tsx`, `app/Shell.tsx`, `app/TopBar.tsx`, `app/route.ts` | Replace the current Home/Shell split with a common frame, source-specific children and a single responsive navigation map. | Shared skip link, source indicator, mode, preferences, alert region and selection context. Retain lazy research loading. |
| `sim/client.ts`, `api/client.ts`, `sim/telemetry.ts` | Reuse polling and session logic. Add pure selectors for the fixed readings, freshness and source-aware evidence. | One accepted snapshot per tick. No per-widget polling or UI clock pretending to be telemetry. |
| `home/HomeView.tsx`, `sim/PlantView.tsx`, `sim/GridView.tsx` | Extract a shared plant workspace around `Plant3D`, `PlantDrawing`, equipment list, `useSceneDrive` and inspector. | One WebGL canvas. Preserve selection and focus on fallback. No new simulator commands. |
| `sim/SimAlarmsView.tsx`, `sim/parts.tsx` | Keep the alarm table, trend dialog and authorised command buttons. Add a pure occurrence reducer and an optional shell audio side effect. | Display updates never depend on sound, model output or acknowledgement success. |
| `sim/ControlsView.tsx`, `sim/FaultsView.tsx` | Recompose existing faceplates and instructor tools around the same command functions. | Only existing authorised paths issue simulator writes. Preserve server rejection and audit. |
| New learning modules | One glossary, tour metadata, local replay clock and question resolver. | Read-only types and source-aware selectors. No import of the command desk, operator credentials or write clients. |
| Research views and `app/ResearchLock.tsx` | Reuse the existing lock and source-specific routes behind More tools. | Historical data never enters the live alert reducer or simulator control logic. |

### Data flow and dependencies

```mermaid
flowchart TD
    S[Simulator state and events] --> Q[Validate freshness and run]
    Q --> K[Readings, scene and trends]
    Q --> A[Live alarm occurrences]
    A --> B[Banner and alarm history]
    A --> L[Audio eligibility]
    Q --> E[Read-only evidence]
    E --> I[Contextual explanations]
    P[Local replay clock] --> D[Isolated demo and practice]
    H[Research unlock] --> R[Historical workspace]
    O[Signed-in human] --> C[Role and sequence checks]
    C --> V[Simulator validation and audit]
```

The absence of a link from advice to commands is intentional. Changing a presentation mode never creates a session. Resetting a lesson never sends a command. Source changes dispose timers and clear stale selections. Keep independent run IDs, time bases and error states.

## Stage gates

| Stage | Deliverable and dependencies | Evidence required before promotion |
| --- | --- | --- |
| 0 · Design review | Master spec, route map and interactive gallery in development only. | Exercise normal, warning, stale and critical states in both modes. Inspect widths and keyboard behaviour. Verify fixture isolation and visual contrast. |
| 1 · Foundations | Update `frontend/DESIGN.md` and `design/tokens.json` together. Regenerate token outputs, retain `dx-*` primitives, Geist/Mono and existing theme preference. Add motion and stronger functional border roles. | Automated contrast for both themes, reduced-motion checks, no persisted auth or command data. Review legacy screens in both themes before enabling global tokens. |
| 2 · Shell and permissions | Migrate Home into the shared frame. Introduce Explorer/Operator, grouped navigation, one source label, responsive drawer and guarded preferences. | All 18 routes and encoded parameters round-trip. One active page, skip link, keyboard escape and focus restoration. Browser Back works. Operator mode as guest still cannot write. Existing emergency access remains reachable. |
| 3 · Readings and exploration | Add quality-aware selectors before consumers. Build the four fixed readings, shared 3D/2D/list inspection, interruptible camera, fullscreen and restrained industrial setting. | Test missing grid, partial zone, legitimate zeros, stale meter, old responses, disconnect and fresh recovery. Preserve selection across drawing and context loss. Verify no silent fallback to calculated export. |
| 4 · Alarms and controls | Establish authoritative severity and occurrence mapping, then persistent banners and incident grouping. Retain loop ownership, historical trend, filters, audit and existing command workflow. | Test guest, operator and instructor, expired session, rejected acknowledgement, stale gaps and multiple unrelated alarms. No grouping without explicit relationships. Exercise AUTO/MANUAL, invalid setpoints, shutdown lock and emergency route. |
| 5 · Audible Level 3 | Only after stage 4 supports reliable identities. Implement one offline audio manager with gesture unlock, mute, occurrence silence and cleanup. | Fake clock/audio tests cover the full [lifecycle](FRONTEND_MASTER.md#level-3-audio-lifecycle). Browser check blocked audio and multi-tab behaviour. Confirm no sound from warnings, reconnect backlog, replay or research. Review cadence intentionally before release. |
| 6 · Monitoring and explanations | Linked trends, time controls, history, glossary, deterministic offline questions, evidence and forecast provenance. | Keyboard and chart table parity, missing intervals, unsupported questions, conflicting aliases, stale responses and inaccessible models. No generic answer or command invocation. Keep persistence and model limits visible. |
| 7 · Guided learning | Seven stops, five isolated practice scenarios, one chaptered 150-second replay and reduced-motion behaviour. | Exercise all steps, chapter jumps, replay seek, repeat Reset and source switches. Verify no simulator writes, phantom alarms, leaked data or duplicated timers. Check tour progress separately from startup route. |
| 8 · Release review | First-time user trials, accessibility, mobile and performance pass. Retire only superseded UI after parity. Update guides and demo when the UI actually ships. | Compare first meaningful readings, scene load and interaction responsiveness with baseline on the same device. Record usability outcomes and fixes. Verify launch from a clean checkout, CI, reproducibility and post-merge main run. |

### Verification for each production PR

Run from the repository root with the project environment active. Keep the full existing workflow. The browser checks supplement automated coverage.

```sh
python -X utf8 -m scripts.provenance.repro_check --tests
docker compose config --quiet
cd frontend
npm run lint -- --max-warnings=0
npm run tokens:check
npm run tokens:contrast
npm test
npm run build
```

When token sources change, run `npm run tokens` first and review generated changes. Never update a hash to hide a mismatch. Only refresh tracked provenance when a legitimate covered artifact changes. Check the output of a production build for development fixture strings and test the existing Docker startup without the excluded workbook. Require Frontend, Python on Ubuntu and Windows, and Standalone Docker startup. Use the PR head actually tested.

**Release blockers.** Any path from advice or a replay to a command, lost emergency access, stale information shown as current, unknown data rendered as healthy, missed critical visual alert, repeated nuisance audio, broken keyboard escape or lost audit history blocks promotion. Revert the smallest affected PR through a new branch. Keep prior views reachable until parity is verified. Never undo an unrelated change, weaken the protected branch or alter simulator physics to accommodate a layout.
