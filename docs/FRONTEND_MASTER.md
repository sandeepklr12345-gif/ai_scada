# AI-SCADA | Explorer and Operator experience

**Design target · 14 December 2026 · Release baseline [4708daa](https://github.com/sandeepklr12345-gif/ai_scada/tree/4708daa42dba3e3d714732bc3ccd176ee615b655)**

A first-time visitor should be able to point to the generator, follow electricity to the grid and explain why a missing meter reading matters. An operator should be able to investigate the same event without losing the alarm, its history or access to authorised simulator commands.

[Implementation and verification plan](FRONTEND_MIGRATION.md) · [Current behaviour](FRONTEND_SPEC.md) · [Current design rules](../frontend/DESIGN.md)

This is the target for the next release. The dev gallery previews selected states using fixtures. Production retains its current design until each migration gate passes. ISA-101 and EEMUA 191 inform the design. No compliance or real-plant fitness claim is implied.

## 1. The first minute

| Moment | What the visitor sees | What the visitor can do |
| --- | --- | --- |
| Arrival | One “Simulated plant” source label, four readings, 3D plant and a small welcome strip. “See how steam becomes electricity.” | Start tour, dismiss or select equipment immediately. No sign-in or blocking dialogue. |
| First selection | “The generator turns the spinning turbine’s motion into electricity.” Its reading, unit, meaning and freshness appear together. | Inspect any machine from the scene, drawing or keyboard list. Camera stays put. |
| Follow the flow | The transformer raises voltage. Grid delivery shows who receives the power. | Follow the guided route or jump directly to Grid. |
| Something changes | “The export meter stopped updating. We can’t tell how much power is leaving the plant.” | Locate the meter, see the last valid timestamp separately and inspect a gap in the trend. |
| Return | Overview opens predictably. A short Resume tour action appears if applicable. | Keep exploring or switch to Operator. Only an explicit deep link opens another page. |

**Proposed usability gate.** Ask five first-time visitors, without coaching, to find net export, explain a transformer, identify a stale reading and locate an alarm. Aim for at least four successful completions per task within one minute each and zero interpretations of missing power as zero power. Record errors and time to first equipment selection. These are proposed targets, not study results.

## 2. One shell, two levels of detail

- **Explorer** opens first. Equipment names, short explanations, comparisons, suggested questions and glossary buttons are visible. Summarise evidence before showing raw tags.
- **Operator** increases information density. Show units, timestamps, active limits, individual alarms, loop faceplates, trends and audit history. Promote Controls to primary navigation. Hide inline glossary icons. Mode is a display choice. A visitor selecting Operator remains read-only.
- **Authority** comes only from the signed-in session and its allowed actions. Reuse `whyNot`, sequence checks and server validation. OPERATOR can operate within their action set. INSTRUCTOR additionally has fault, speed, wear and pause privileges. Keep research unlock separate. Never offer a generic login that grants simulated commands to visitors.
- **Sources** are mutually explicit. Live simulation uses the local simulator. Demo and practice use separate local replays, with a persistent “Demo replay” or “Practice replay” label and independent clock. Research uses historical data and its existing unlock boundary. None of these three read-only contexts can send simulator commands, acknowledge a live alarm or produce live alarm audio. Keep a separate real simulator alert visible to a signed-in operator if their live monitoring session continues. Otherwise explicitly signal that live monitoring has ended before changing context.
- **Shell anatomy** from top to bottom — skip link, brand, source, Explorer/Operator switch, sound status, theme, session, persistent alarm region, then content. Sidebar at left. Keep the existing emergency action reachable in authorised simulation contexts, including expanded views, with existing confirmation and disabled reasons. Never cover it with the welcome strip or assistant.
- **Preferences** use guarded, versioned local storage. Remember theme, presentation mode, sidebar collapse, expanded plant preference and global audio mute. Separately remember tour progress and welcome dismissal. Never persist authority, active incidents, one-event silence or an unfinished command as preferences. Reuse guarded theme and plant-view storage. Honour explicit saved 2D or list choices. Native fullscreen starts only with a user gesture. Restore the expanded layout and offer “Enter fullscreen” on return. Escape must always provide a way out.
- **Fixed layout** in v1. No KPI picker, drag-and-drop, saved dashboards, extra dependencies for animations or duplicate desktop/mobile apps.

### Where the current screens go

Preserve hash links, route parameters, Back/Forward, current-page indication and research source selection. Names below describe navigation groups. Routes in code font already exist. New experiences are named explicitly.

| Destination | Existing routes or new surface | Layout and interaction |
| --- | --- | --- |
| Overview | `#/home` | Four fixed readings, plant viewport, optional welcome strip and tour. Keep current alarms and maintenance proposals available through summary links. Missing health data says “Health data unavailable”. |
| Explore | `#/plant`, `#/grid` | Same scene and selection model as Overview. Plant / Grid switch, 3D / Drawing / List, labels, fullscreen and a single inspector. Grid shows demand, delivery, losses, substation and feeder groups. |
| Monitoring | `#/trends` | Compact plots open into linked charts with shared time cursor, units, event markers, keyboard position controls and table alternative. Show reference ranges only when supplied. Live, 10 min, 30 min, 1 hour and custom ranges respect retention and actual sampling. |
| Alarms | `#/sim-alarms` | Persistent summary, individual rows, New / Acknowledged / Cleared filters, incidents, event chronology and command audit. Retain the trend dialog with up to ten minutes before onset, the limit and subsequent data. |
| AI Insights | `#/sim-forecast`, `#/health`, `#/sim-checks`, new contextual drawer | Forecast horizons, machine health, maintenance evidence, model checks and grounded questions. No command buttons in answers. |
| Simulation Lab | `#/faults` plus new replay catalogue | Five guided scenarios, replay controls, Reset and outcome summary. Separate instructor-only manual fault tools from public replays. |
| Controls | `#/controls` | Primary in Operator, More tools in Explorer. Group by loop, show mode, current value, target, expected effect, limits, sequence owner and reason for blocked actions. Links from inspectors preserve context. |
| More tools | `#/sim-details`, demo, glossary and preferences | Technical details, chaptered demo, searchable glossary and appearance. A visible shortcut also starts the demo from Overview. |
| Research under More tools | `#/overview`, `#/forecast`, `#/alarms`, `#/sensor-cards`, `#/outage-risk`, `#/lineage`, `#/details` | Retain unlock, replay banner, historical time, readiness, evidence and provenance. Separate outage analytics from plant time series. `#/overview` remains a research bookmark. |

### Viewport and navigation

Desktop from 1280 px uses a labelled sidebar, expanded on first visit, with manual collapse to a compact Menu control. Aim for the scene to occupy roughly three quarters of the available work area before selection. Use the remaining space for the fixed readings and tools. An inspector opens at right, around 340–380 px. It replaces the assistant when space is limited. Users can return to their selection with one action. No nested card stacks.

At 768–1279 px use a labelled drawer and a docked or bottom inspector according to available space. Below 768 px show all four readings in a 2 × 2 grid, a simple plant view, list access and stacked details. Prioritise monitoring, explanations and alarms. No new mobile control console. Preserve access to existing authorised controls and interlocks via explicit routes. Test at 320, 390, 768, 1024, 1280 and 1440 px and at 200% zoom. Confine scrolling for wide data to labelled regions.

### Reading contract

Use a single accepted simulator snapshot and clock for the four readings. Keep the labels in place through loading, disconnection and missing data. Show a reason in place of a number. The scheduler wakes at 4 Hz, physics advances in one-second steps and the current dashboard samples state about once per second. Render each accepted value immediately.

| Fixed reading | Source and meaning | Invalid or unknown |
| --- | --- | --- |
| Net export · MW | `tags.gt_export_mw` at the transformer export meter. “Power leaving the plant.” Gross generator output `tags.power` belongs in the generator inspector. | Withhold for stale or absent meter evidence. Never substitute `grid.export_mw`, which is calculated before meter errors. |
| Local demand · MW | Sum `grid.zones[].demand_mw` for all modelled zones, including isolated zones. “Power requested by local consumers.” | Withhold if the grid, zone set or any required demand is missing. Never substitute generator target or delivered load. |
| Grid losses · MW | Sum `grid.line_loss_mw`, `grid.station_loss_mw` and `grid.feeder_loss_mw` from the same grid calculation. “Power lost between the sending bus and local consumers.” | Withhold on missing components or untrusted grid snapshot. Label this model calculation separately from meter-based transformer losses. |
| Plant state | `state` with sequence `stage`, pause and connection context. “Running”, “Starting”, “Stopping”, “Offline” or “Tripped”. | A failed connection is “State unavailable”. Never infer stopped, healthy or zero. |

Local demand covers a subset of the network. The wider grid may take surplus. The four readings cannot be treated as a balance equation. Use “440 MW of 600 MW rated output” only for gross output. Reject non-finite values, preserve valid zeroes and keep units visible.

When `gt_export_age_s > 0`, hide live export, paired transformer loss estimates, residual and margin across every surface, including chart points and assistant answers. Treat missing or invalid age as unverified when freshness is required. Separately timestamp the last good sample. Keep chart gaps. Do not carry values forward or interpolate. Withhold anything depending on stale data. An independently calculated grid loss can remain visible with its own source and freshness. Resume only on validated fresh data. Never infer leakage from a meter difference alone.

## 3. Interaction scripts

**Inspection.** Select by pointer, touch, 2D diagram or equipment list. Show the name, one sentence about the purpose, fresh measurements, health if available, then “Why?”, “View trend” and an explicit “Focus camera”. Close restores focus to the initiating control. Dragging or Escape cancels camera travel at the current pose. Escape closes the topmost layer first. Never move the camera on selection, alert arrival or a data refresh. Keep one selection across views. If WebGL is unavailable, the context is lost or a scene chunk fails, retain selection and show the drawing with a clear reason and list alternative.

**3D.** Keep the current engineering geometry. Add restrained ground materials, fencing, walkways and soft shadows within the existing performance envelope. Allow orbit, zoom and rotation. Show equipment names on hover and focus. Default to major labels in Explorer and selection-only in Operator. Provide a labels toggle, hide collisions and keep the equipment list complete. Use animation for simulated steam, water and electricity direction. Retain text keys and static paths in reduced motion. Highlight affected equipment with a labelled outline. Never suggest a confirmed fault location when only a meter has failed.

**Seven-step tour.** Overview → Boiler → Turbine → Generator → Transformer → Grid delivery → AI monitoring. Combine transmission, substation, distribution and consumers in Grid delivery. Each stop answers one question, points to a component and gives an optional inspection task. Previous, Next, Exit and Resume work by keyboard. Only the tour offers a guided follow-the-electricity journey. Autoplay is opt-in, pauses on inspection, hidden tabs or urgent alerts, and stays off under reduced motion. Pausing the tour never pauses the simulator.

**One demo.** Reuse a single local 150-second timeline with chapter jumps, pause and restart. Each jump restores the correct state, preceding context and time. A presenter can jump directly to Fault and AI advice for a short pitch. No duplicate one-minute implementation.

| Chapter | Time | Visitor takeaway |
| --- | --- | --- |
| Overview | 0–20 s | This is a simulated 600 MW unit. Four readings describe its present condition. |
| Flow | 20–55 s | Steam spins a turbine. The generator feeds the transformer and grid. |
| Fault | 55–85 s | A stopped export meter makes a reading untrustworthy. Generation may continue. |
| AI advice | 85–120 s | Explain the age and missing loss estimate, show supporting samples and acknowledge uncertainty. |
| Recovery | 120–150 s | Fresh data returns. History retains the gap. Show what changed and what remains unknown. |

**Practice.** Each scenario has a question, baseline, event, observation, outcome and Reset. Reset restores only its own initial fixture, timeline, local selection, annotations and local alarm state. It never calls `reset_trip`, clears a shared fault or rewinds the actual simulator. Author fixtures from traceable isolated runs with documented inputs and run identifiers. Validate realism before publication. Avoid commands, credentials or personal data in fixtures.

| Scenario | Watch for | Completion evidence |
| --- | --- | --- |
| Demand ramp | Local demand, supply, target and delivered power | Identify the first change and any unmet load. Do not assume load-follow control. |
| Transformer overheating | Cooling state, oil and winding trends | Identify the observed change and distinguish a possible cause from an explicit fault. |
| Stale meter | Increasing export age, missing derived readings | Explain why absent power is different from zero. Fresh recovery leaves a chart gap. |
| Transmission fault | Circuit availability, loading, delivery | Identify affected paths or zones from recorded evidence. Avoid inventing an outage. |
| Emergency shutdown | First-out evidence, unit state, sequence locks | Explain why the controls are unavailable. Replay reset leaves the live unit untouched. |

**Learning and advice.** One `glossary.ts` record per term supplies the short definition, example, aliases and related equipment. Explorer popovers are clickable, focusable, dismissible and reachable without hover. The full glossary is searchable. Use a shared deterministic resolver for suggested questions and free text. Normalise case and punctuation, match whole phrases and explicit aliases, bind equipment and source, reject ambiguous matches, then check evidence freshness before rendering. Unsupported query → “I can explain this machine’s purpose, readings or active alarms. Which would you like?” No generic generated answer, network model, external key or command intent.

Use **observation → possible explanation → effect → recommended review → evidence**. Link to the exact trend, rule, source, model card or relevant benchmark where available. Retain persistence labels, unavailable estimates and limits. Never manufacture confidence or convert a forecast into a current measurement. Correlated changes alone establish chronology, not causality. Linked graphs and highlighting for cause and effect are a provisional default from round 3. The timeline stays usable as plain text.

## 4. Alarm and control contract

1. Keep **priority, acknowledgement and quality independent**. Information uses neutral text with an information icon. Amber signals warning. Red signals critical. Unknown or stale quality uses a distinct grey symbol and words. Never infer criticality from “New”, a colour, one high reading or a textual match.
2. A persistent banner names the highest priority condition and the number of others. Show the affected component, impact if known, Locate fault, Silence for audible criticals and Investigate. Locate opens selection without an automatic camera jump. Keep critical notices visible when muted, acknowledged, in fullscreen and behind no overlay. Acknowledged active alarms retain priority until cleared.
3. Group only when simulator-defined fault relationships identify the link. Use the same run and explicit subsystem/fault identity. Without sufficient evidence list separately. Preserve every individual occurrence, timestamp, severity, acknowledgement, source and chronological entry. No bulk acknowledgement via grouping.
4. Preserve the existing alarm API and event log. Today `SimAlarm` exposes `id`, `since_s`, severity, state and acknowledgement. `SimEvent` has an event id and kind. A trip may exist as `first_out` without an acknowledgeable alarm. Verify the mapping before enabling sound. If an authoritative occurrence or relationship is missing, add a reviewed, additive simulator contract first. Never infer links by matching descriptions.
5. Operator actions use current role and sequence state at render and submission. Preserve AUTO/MANUAL ownership, hidden manual editor in AUTO, numeric validation, bounds and disabled reasons. Show effect before a disruptive command. Handle denial, timeout and session expiry without claiming success. Do not retry writes automatically. Preserve the existing EmergencyStop flow, interlocks and audit trail. Never add an extra prompt there.

### Level 3 audio lifecycle

Only new **live simulator** critical occurrences may ring. Accept an explicit CRITICAL alarm, an authoritative new trip, or a confirmed Level 3 HUMAN_ONLY event from the live source. Historical decision rows, practice, demo, forecasts, INFO, WARNING and ordinary new alarms remain silent. The current decision engine can emit HUMAN_ONLY outside live operation. That string alone never qualifies.

| Input | Sound behaviour | Visible behaviour |
| --- | --- | --- |
| Initial snapshot, new run or reconnect | Establish a baseline silently. Do not replay backlog. | Show all known active conditions, existing acknowledgement and connection quality. |
| New critical or genuine escalation | Register once, using run + stable occurrence identity. Coalesce duplicate representations of the same trip. Use one repeating dual-tone cadence for all eligible occurrences. | Persistent text and icon immediately, independent of browser audio. |
| Repeated poll, event replay or component remount | No new sound or rescheduling. Ignore old responses. | Refresh evidence without stealing focus. |
| Silence | Silence currently ringing occurrences locally. A new independent occurrence can ring. | Keep active and unacknowledged. No write to the simulator. |
| Acknowledge | Remove only the confirmed occurrence after server success. Rejection leaves it eligible. | Mark acknowledged. Other active alarms retain their own state. |
| Clear or verified end of trip | Remove that occurrence. Stop immediately when none are eligible. A later recurrence gets a new identity. | Retain history. Never manufacture an acknowledgement for a trip. |
| Global sound off, blocked or suspended | Stop or suppress output. Persist the mute preference. No queue of past sounds on re-enable. | Text and muted icon distinguish user mute from blocked playback. Offer Enable sound. |
| Stale connection, simulation exit or teardown | Cancel scheduled audio and release resources. Baseline again on reconnect. | Indicate loss of monitoring. Never mark alarms cleared because transport failed. |

Use a single shell-owned Web Audio manager and context, unlocked by the first eligible click or keypress. Handle rejected resume and unsupported browsers visibly. Proposed cadence for operator review is two short, gently enveloped tones followed by a pause, generated locally with bounded gain. Never change system volume. No external media. Keep sound separate from animation preferences. Test silence, mute, two simultaneous events, recurrence, acknowledged-on-arrival, disconnected state, blocked playback, duplicate polls, Strict Mode remounts and cleanup with a fake clock and fake audio context before a deliberate listening trial.

## 5. Visual contract

Geist and Geist Mono are already installed locally. Use Geist 400 for labels and headings, 500 for actions and values. Use tabular Geist Mono for values, timestamps and identifiers. Target 13/18 px secondary, 15/22 px body, 20/26 px inspector titles, 28/34 px headline values. Keep controls in sentence case, preserving technical units and AUTO/MANUAL. Use a 4 px spacing rhythm, 16–24 px gutters, 1 px hairlines and 6–10 px panel corners. No decorative gradients, large shadows, neon, repeated source badges or green normal-state badges.

**Control shapes.** Keep the classic plant selector throughout the workspace. Each option is a separate pill with a thin outline and a 5 px gap. The selected option uses the solid monochrome action and inverse text, even on hover. Group labels are **3D / Drawing / List** (Drawing opens the 2D diagram) and **Explorer / Operator**. Use the shared `--radius-full` for action buttons, toggles and navigation. Keep close buttons circular, with an accessible name. Panels, charts, tables and numeric inputs retain their existing geometry. Preserve distinct alarm priority colours and emergency control affordances.

| Role | Default light | Dark |
| --- | --- | --- |
| Canvas | #FAFAFA | #0A0B0D |
| Surface | #FFFFFF | #121417 |
| Subtle surface | #F2F3F5 | #1A1D22 |
| Hairline | #E4E6EA | #242830 |
| Primary ink and action | #111317 | #EDEDEF |
| Secondary ink | #5C6370 | #8E96A4 |
| Action text | #FFFFFF | #111317 |
| Focus, link and active navigation marker | #2B59C3 | #7BA6FF |

Hairlines are decorative. Use a stronger contrasting edge, text or shape where a boundary communicates state. Preserve separate semantic tokens for warning and critical text, backgrounds and outlines. Change the current indigo data-quality family to legible neutral grey. Process flows can use colour with labels or patterns. Use solid, dashed and labelled series in graphs. Verify all real pairs in both themes, including subtle surfaces, via the existing token generator and contrast gate before global adoption.

| Interaction | Timing |
| --- | --- |
| Sidebar, inspector and dialogs | 200 ms within the 180–220 ms range, cubic-bezier(0.22, 1, 0.36, 1) |
| Button or hover feedback | 120 ms for surface or border only |
| Explicit camera focus | 380 ms ease-out, interrupt on drag or Escape |
| Alarms, measurements, stale flags and keyboard focus | Immediate. No interpolation, delayed state or animated counters. |
| Reduced motion | Zero transitions and camera travel. Static flow markers. No autoplay. |

Provide a visible skip link on focus, one current page, labelled controls and keyboard equivalents to scene gestures. Announce state changes once, never every numeric tick. Restore focus after dismissing an overlay. Keep normal and abnormal states distinguishable without colour or sound.
