import { useEffect, useId, useRef, type CSSProperties, type ReactNode } from 'react'
import type { Theme } from './theme'
import './tokens.css'
import './components.css'

/* Presentational components of the redesign ("drawing sheet" direction, see design/DESIGN.md). They hold no data and
   make no requests: callers pass values in. A missing value is passed as null and shown as NotConnected, never as an
   empty box or a zero. */

export type Origin = 'MEASURED' | 'DERIVED' | 'CONTEXT' | 'STATUS' | 'SIMULATED'

const ORIGIN_HELP: Record<Origin, string> = {
  MEASURED: 'Measured: a stored plant value, replayed',
  DERIVED: 'Derived: computed by a model or rule',
  CONTEXT: 'Context: background information',
  STATUS: 'Status: a state such as READY or NOT READY',
  SIMULATED: 'Simulated: computed by the plant model, not measured on any real unit',
}

function Glyph({ children, size = 10, box = 10 }: { children: ReactNode; size?: number; box?: number }) {
  return (
    <svg className="ds-glyph" viewBox={`0 0 ${box} ${box}`} width={size} height={size} aria-hidden="true" focusable="false">
      {children}
    </svg>
  )
}

/* Shapes borrowed from ISA 5.1 instrument symbols (not a conformant P&ID): a circle is a field instrument, a hexagon a
   computer function, a square a note, a diamond a state, and an open circle with a bar a simulated instrument. */
const ORIGIN_GLYPH: Record<Origin, ReactNode> = {
  MEASURED: <circle cx="6" cy="6" r="4.4" fill="currentColor" />,
  DERIVED: <polygon points="3.2,1.4 8.8,1.4 11.2,6 8.8,10.6 3.2,10.6 0.8,6" fill="none" stroke="currentColor" strokeWidth="1.4" strokeLinejoin="round" />,
  CONTEXT: <rect x="2" y="2" width="8" height="8" fill="none" stroke="currentColor" strokeWidth="1.4" />,
  STATUS: <polygon points="6,0.8 11.2,6 6,11.2 0.8,6" fill="currentColor" />,
  SIMULATED: <path d="M6 1.6a4.4 4.4 0 1 1 0 8.8a4.4 4.4 0 0 1 0-8.8M1.6 6h8.8" fill="none" stroke="currentColor" strokeWidth="1.4" />,
}

/** Origin of a value: instrument shape plus the word. A DERIVED mark with an href links to its run. */
export function OriginChip({ origin, href }: { origin: Origin; href?: string }) {
  const className = `ds-origin ds-origin--${origin.toLowerCase()} t-chip`
  const body = (
    <>
      <Glyph size={12} box={12}>{ORIGIN_GLYPH[origin]}</Glyph>
      <span className="ds-origin-word">{origin}</span>
    </>
  )
  return href ? (
    <a className={className} href={href} title={`${ORIGIN_HELP[origin]}. Open its run.`}>
      {body}
    </a>
  ) : (
    <span className={className} title={ORIGIN_HELP[origin]}>
      {body}
    </span>
  )
}

export type Source = 'layer2' | 'layer1' | 'elia' | 'sim'

const SOURCE_TEXT: Record<Source, string> = {
  layer2: 'LAYER 2 · 600 MW REPLAY · historical',
  layer1: 'LAYER 1 · LAB NODE · not plant data',
  elia: 'ELIA FLEET · research only · not the 600 MW unit',
  sim: 'SIMULATED PLANT · not plant data',
}

/** A stamp. Solid frame = Layer 2, dashed = Layer 1, double = Elia fleet, dotted = simulated plant. */
export function SourceBadge({ source }: { source: Source }) {
  return <span className={`ds-source ds-source--${source} t-chip`}>{SOURCE_TEXT[source]}</span>
}

export type ConnectionState = 'online' | 'updating' | 'idle' | 'unknown' | 'not-connected' | 'checking'

const CONNECTION_TEXT: Record<ConnectionState, string> = {
  online: 'ONLINE',
  updating: 'UPDATING',
  idle: 'IDLE',
  unknown: 'UNKNOWN',
  'not-connected': 'NOT CONNECTED',
  checking: 'CHECKING',
}

const CONNECTION_GLYPH: Record<ConnectionState, ReactNode> = {
  online: <circle cx="5" cy="5" r="3.4" fill="currentColor" />,
  updating: <circle cx="5" cy="5" r="3.4" fill="currentColor" />,
  idle: <circle cx="5" cy="5" r="3.2" fill="none" stroke="currentColor" strokeWidth="1.4" />,
  unknown: <path d="M2 5h6" fill="none" stroke="currentColor" strokeWidth="1.4" />,
  'not-connected': <circle cx="5" cy="5" r="3.2" fill="none" stroke="currentColor" strokeWidth="1.4" strokeDasharray="2 1.6" />,
  checking: <path d="M5 1.6a3.4 3.4 0 1 1-3.4 3.4" fill="none" stroke="currentColor" strokeWidth="1.4" />,
}

/** `hint` is the longer explanation in the tooltip; without it the tooltip repeats the note. */
export function ConnectionPill({ label, state, note, hint }: { label: string; state: ConnectionState; note?: string; hint?: string }) {
  return (
    <span className={`ds-pill ds-pill--${state} t-chip`} title={hint ?? note}>
      <Glyph>{CONNECTION_GLYPH[state]}</Glyph>
      <span className="ds-pill-label">{label}</span>
      <strong>{CONNECTION_TEXT[state]}</strong>
      {note ? <small>{note}</small> : null}
    </span>
  )
}

export type StatusItem = { label: string; state: ConnectionState; note?: string; hint?: string }

/* Worst first: the icon shows the most serious state of all the connections it stands for. */
const STATE_RANK: ConnectionState[] = ['not-connected', 'unknown', 'checking', 'idle', 'updating', 'online']

/** One icon for every connection. Tapping it opens a panel with each connection in full, and `children` (the display
    settings) at the end. A native popover: Escape and a tap outside close it, and focus goes back to the icon. */
export function StatusMenu({ items, children }: { items: StatusItem[]; children?: ReactNode }) {
  const id = useId()
  const button = useRef<HTMLButtonElement>(null)
  const panel = useRef<HTMLDivElement>(null)
  const worst = items.reduce<ConnectionState>((w, i) => (STATE_RANK.indexOf(i.state) < STATE_RANK.indexOf(w) ? i.state : w), 'online')
  const summary = items.map((i) => `${i.label} ${CONNECTION_TEXT[i.state]}${i.note ? ` (${i.note})` : ''}`).join(', ')
  useEffect(() => {
    const el = panel.current
    if (!el) return
    const place = (event: Event) => {
      if ((event as ToggleEvent).newState !== 'open' || !button.current) return
      const r = button.current.getBoundingClientRect()
      el.style.top = `${Math.round(r.bottom + 4)}px`
      el.style.right = `${Math.max(8, Math.round(document.documentElement.clientWidth - r.right))}px`
    }
    const close = () => el.matches(':popover-open') && el.hidePopover()
    el.addEventListener('beforetoggle', place)
    window.addEventListener('resize', close)
    return () => { el.removeEventListener('beforetoggle', place); window.removeEventListener('resize', close) }
  }, [])
  return (
    <>
      <button ref={button} type="button" className={`ds-status-icon ds-status-icon--${worst}`} popoverTarget={id} aria-label={`Connection status: ${summary}. Show details.`} title={summary}>
        <Glyph size={16}>{CONNECTION_GLYPH[worst]}</Glyph>
      </button>
      <div ref={panel} id={id} popover="auto" className="ds-status-panel" aria-label="Connection status">
        <p className="ds-status-head t-chip">Connections</p>
        <ul>
          {items.map((item) => (
            <li key={item.label}>
              <ConnectionPill {...item} />
              {item.hint && item.hint !== item.note ? <p>{item.hint}</p> : null}
            </li>
          ))}
        </ul>
        {children ? (
          <div className="ds-status-display">
            <span className="t-chip">Display</span>
            {children}
          </div>
        ) : null}
      </div>
    </>
  )
}

export type TitleField = { label: string; value: string | null }

type BannerProps = { text: string; fields?: TitleField[]; children?: ReactNode }

/** The title block of a drawing, on every view. The sentence comes from the service behind the view; this component does not invent it. */
function TitleBlock({ mode, origin, text, fields, children }: BannerProps & { mode: string; origin: Origin }) {
  return (
    <header className={`ds-title${origin === 'SIMULATED' ? ' ds-title--sim' : ''}`} role="note">
      <div className="ds-title-mode">
        <OriginChip origin={origin} />
        <strong className="t-heading-md">{mode}</strong>
      </div>
      <p className="ds-title-text">{text}</p>
      {fields?.map((field) => (
        <div key={field.label} className="ds-title-field">
          <span className="t-chip">{field.label}</span>
          {field.value === null ? <NotConnected compact /> : <span className="t-value-md">{field.value}</span>}
        </div>
      ))}
      {children ? <div className="ds-title-end">{children}</div> : null}
    </header>
  )
}

/** The sentence is the one of GET /contract/banner. */
export const ReplayBanner = (props: BannerProps) => <TitleBlock mode="Historical replay" origin="CONTEXT" {...props} />
/** The sentence is the note of GET /sim/status. */
export const SimulationBanner = (props: BannerProps) => <TitleBlock mode="SIMULATED PLANT" origin="SIMULATED" {...props} />

export function ReadinessChip({ ready }: { ready: boolean }) {
  return (
    <span className={`ds-readiness t-chip ${ready ? 'ds-readiness--ready' : 'ds-readiness--not-ready'}`}>
      <Glyph>
        {ready ? (
          <path d="M1.8 5.4 4.1 7.6 8.3 2.6" fill="none" stroke="currentColor" strokeWidth="1.6" />
        ) : (
          <>
            <circle cx="5" cy="5" r="3.4" fill="none" stroke="currentColor" strokeWidth="1.3" />
            <path d="M2.6 7.4 7.4 2.6" stroke="currentColor" strokeWidth="1.3" />
          </>
        )}
      </Glyph>
      {ready ? 'READY' : 'NOT READY'}
    </span>
  )
}

export type Level = 1 | 2 | 3

const LEVEL_TEXT: Record<Level, string> = {
  1: 'LEVEL 1 · AUTOMATIC',
  2: 'LEVEL 2 · APPROVAL REQUIRED',
  3: 'LEVEL 3 · HUMAN ONLY',
}

const LEVEL_GLYPH: Record<Level, ReactNode> = {
  1: <circle cx="5" cy="5" r="2" fill="currentColor" />,
  2: <polygon points="5,0.8 9.4,9 0.6,9" fill="currentColor" />,
  3: <polygon points="3.2,0.6 6.8,0.6 9.4,3.2 9.4,6.8 6.8,9.4 3.2,9.4 0.6,6.8 0.6,3.2" fill="currentColor" />,
}

/** Decision level. Level 1 is never stored, so it appears as neutral text only. */
export function SeverityBadge({ level }: { level: Level }) {
  return (
    <span className={`ds-severity ds-severity--l${level} t-chip`}>
      <Glyph>{LEVEL_GLYPH[level]}</Glyph>
      {LEVEL_TEXT[level]}
    </span>
  )
}

/** A data-quality flag in plain language. Indigo, rectangular: never the shape or colour of a severity badge. */
export function QualityBadge({ children }: { children: ReactNode }) {
  return (
    <span className="ds-quality">
      <Glyph>
        <circle cx="5" cy="5" r="4" fill="none" stroke="currentColor" strokeWidth="1.1" />
        <rect x="4.4" y="4.2" width="1.2" height="3.4" fill="currentColor" />
        <rect x="4.4" y="2.3" width="1.2" height="1.2" fill="currentColor" />
      </Glyph>
      {children}
    </span>
  )
}

/** What a value shows when it has no source. Never an empty box, never a zero, never a sample number. */
export function NotConnected({ reason, compact = false }: { reason?: string; compact?: boolean }) {
  return (
    <span className={`ds-notconnected${compact ? ' ds-notconnected--compact' : ''}`}>
      <strong className="t-chip">NOT CONNECTED</strong>
      {reason ? <small>{reason}</small> : null}
    </span>
  )
}

/** Shown but never active. It stays focusable so a keyboard user can read why it does nothing. */
export function DisabledAction({ label, describedBy }: { label: string; describedBy?: string }) {
  return (
    <button
      type="button"
      className="ds-action"
      aria-disabled="true"
      aria-describedby={describedBy}
      onClick={(event) => event.preventDefault()}
    >
      {label}
    </button>
  )
}

export type ReadoutScale = { min: string; max: string; fraction: number }

/** One instrument reading as a ruled row: label and replay time left, value right, an optional analog scale below. */
export function Readout(props: { label: string; value: string | null; unit: string; origin: Origin; time: string | null; reason?: string; scale?: ReadoutScale }) {
  const { label, value, unit, origin, time, reason, scale } = props
  return (
    <article className="ds-readout">
      <h3 className="ds-readout-label t-label-md">{label}</h3>
      {value === null ? (
        <div className="ds-readout-value"><NotConnected reason={reason} /></div>
      ) : (
        <p className="ds-readout-value">
          <span className="t-readout">{value}</span>
          <span className="t-caption">{unit}</span>
        </p>
      )}
      <p className="ds-readout-meta">
        {value === null ? null : <OriginChip origin={origin} />}
        <span className="t-value-sm">{value === null || time === null ? 'no replay time' : time}</span>
      </p>
      {scale && value !== null ? (
        <div className="ds-scale" role="img" aria-label={`${value} ${unit} on a scale from ${scale.min} to ${scale.max}`}>
          <span className="t-caption">{scale.min}</span>
          <span className="ds-scale-track"><i style={{ width: `${Math.min(1, Math.max(0, scale.fraction)) * 100}%` }} /></span>
          <span className="t-caption">{scale.max}</span>
        </div>
      ) : null}
    </article>
  )
}

/** A titled region: a heavy rule above, a hairline under the title. Used in place of a boxed card. */
export function Sheet({ title, meta, children }: { title: string; meta?: ReactNode; children: ReactNode }) {
  return (
    <section className="ds-sheet" aria-label={title}>
      <header>
        <h2 className="t-heading-lg">{title}</h2>
        {meta ? <div>{meta}</div> : null}
      </header>
      {children}
    </section>
  )
}

export function ChartFrame(props: { title: string; unit: string; legend?: ReactNode; connected: boolean; reason?: string; children?: ReactNode }) {
  const { title, unit, legend, connected, reason, children } = props
  return (
    <section className="ds-chart" aria-label={title}>
      <header>
        <h3 className="t-heading-md">{title}</h3>
        <span className="t-caption">{unit}</span>
      </header>
      <div className="ds-chart-plot">{connected ? children : <NotConnected reason={reason} />}</div>
      {legend ? <footer className="ds-legend">{legend}</footer> : null}
    </section>
  )
}

/** A stored decision. A part the server could not read is null, and `raw` then holds the stored text, shown as it is. */
export type DecisionEvent = {
  time: string
  level: Level | null
  action: string | null
  reason: string | null
  status: string
  raw?: string
}

const NOT_READ = <span className="t-caption ds-muted">not read</span>

/** One row of the decision log. Tag, value-versus-limit and acknowledgement have no source and say so. */
export function DecisionRow({ event, selected = false }: { event: DecisionEvent; selected?: boolean }) {
  return (
    <div className={`ds-row${selected ? ' ds-row--selected' : ''}`} role="row">
      <span className="t-value-sm" role="cell">{event.time}</span>
      <span role="cell">{event.level === null ? <QualityBadge>Level not read</QualityBadge> : <SeverityBadge level={event.level} />}</span>
      <span className="t-tag" role="cell">{event.action ?? NOT_READ}</span>
      <span className="t-body-md ds-row-reason" role="cell">{event.reason ?? (event.raw ? <>Stored text: {event.raw}</> : NOT_READ)}</span>
      <span role="cell"><OriginChip origin="STATUS" /> <span className="t-value-sm">{event.status}</span></span>
      <span role="cell"><NotConnected compact /></span>
      <span role="cell"><NotConnected compact /></span>
      <span role="cell"><NotConnected compact /></span>
    </div>
  )
}

export function DecisionRowHeader() {
  return (
    <div className="ds-row ds-row--header" role="row">
      {['Time (replay clock)', 'Level', 'Action', 'Reason', 'Status', 'Tag', 'Value vs limit', 'Acknowledged'].map((h) => (
        <span key={h} className="t-heading-md" role="columnheader">{h}</span>
      ))}
    </div>
  )
}

/** An annunciator window for the latest stored decision. Lit at its level, or dark and dashed when nothing is stored.
    `unavailable` is the reason the decision route gave no answer (failed or still loading): the window then says so
    instead of "no stored event", which would read as a quiet plant.
    The four actions underneath are shown disabled: there is no write route. */
export function DecisionCard({ event, runHref, arrived = false, unavailable = null }: { event: (DecisionEvent & { level: 2 | 3 }) | null; runHref: string; arrived?: boolean; unavailable?: string | null }) {
  const lit = event !== null && unavailable === null
  const state = lit ? `ds-ann--l${event.level}${arrived ? ' ds-ann--arrived' : ''}` : 'ds-ann--dark'
  return (
    <div className="ds-ann-wrap">
      <section className={`ds-ann ${state}`} aria-label="Latest stored decision">
        {unavailable !== null ? (
          <>
            <header><span className="t-chip">Latest stored decision</span></header>
            <p className="ds-ann-legend t-value-lg">NOT CONNECTED</p>
            <p className="t-body-sm">{unavailable}</p>
          </>
        ) : event ? (
          <>
            <header>
              <SeverityBadge level={event.level} />
              <OriginChip origin="DERIVED" href={runHref} />
            </header>
            <p className="ds-ann-legend t-value-lg">{event.action ?? 'NOT READ'}</p>
            <p className="t-body-md">{event.reason ?? event.raw ?? ''}</p>
            <p className="t-value-sm">{event.time} · replay clock</p>
          </>
        ) : (
          <>
            <header><span className="t-chip">Latest stored decision</span></header>
            <p className="ds-ann-legend t-value-lg">NO STORED EVENT</p>
            <p className="t-body-sm">Level 1 (automatic) decisions are never stored, so a quiet window shows nothing.</p>
          </>
        )}
      </section>
      <div className="ds-ann-actions">
        {['Acknowledge', 'Approve', 'Reject', 'Override'].map((label) => (
          <DisabledAction key={label} label={label} describedBy="ds-no-write" />
        ))}
        <small id="ds-no-write" className="t-caption">Not connected: no write route. Nothing here can change the plant.</small>
      </div>
    </div>
  )
}

export function LaneLabel({ children }: { children: ReactNode }) {
  return <p className="ds-lane t-chip">{children}</p>
}

export type NavGlyph = 'plant' | 'forecast' | 'alarms' | 'cards' | 'outage' | 'lineage' | 'controls' | 'trends' | 'health' | 'faults'

/* 16 px line icons, one per view, drawn with currentColor so they follow the item's state. */
const NAV_GLYPH: Record<NavGlyph, ReactNode> = {
  plant: <path d="M2 13V7l4 2V6l4 2V3h4v10zM2 13h12" />,
  forecast: <path d="M2 13h12M3 10l3-3 2.5 2L13 4M10.5 4H13v2.5" />,
  alarms: <path d="M8 2.5 14 13H2zM8 6.5v3M8 11v.5" />,
  cards: <path d="M2.5 3.5h11v9h-11zM2.5 6.5h11M5 9.5h3" />,
  controls: <path d="M4 2v12M8 2v12M12 2v12M2.5 5.5h3M6.5 10h3M10.5 4h3" />,
  trends: <path d="M1.5 8h3l1.5-4 3 8 1.5-4h4" />,
  health: <path d="M2.5 4h11M2.5 8h11M2.5 12h11M5 2.5v3M11 6.5v3M7.5 10.5v3" />,
  faults: <path d="M1.5 9.5h4l5-4.5M10.5 9.5h4M8 12v2M8 2v1.5" />,
  outage: <path d="M9 1.5 4 9h4l-1 5.5L12 7H8z" />,
  lineage: (
    <>
      <circle cx="3.5" cy="8" r="1.6" />
      <circle cx="12.5" cy="3.8" r="1.6" />
      <circle cx="12.5" cy="12.2" r="1.6" />
      <path d="M5.1 8h2.2l3.6-3.4M7.3 8l3.6 3.4" />
    </>
  ),
}

export function NavRailItem({ label, glyph, active = false, iconOnly = false, href = '#/design' }: { label: string; glyph: NavGlyph; active?: boolean; iconOnly?: boolean; href?: string }) {
  return (
    <a className={`ds-nav${active ? ' ds-nav--active' : ''}${iconOnly ? ' ds-nav--icon' : ''}`} href={href} aria-current={active ? 'page' : undefined} title={label}>
      <svg className="ds-nav-icon" viewBox="0 0 16 16" width="18" height="18" fill="none" stroke="currentColor" strokeWidth="1.5" strokeLinejoin="round" strokeLinecap="round" aria-hidden="true" focusable="false">
        {NAV_GLYPH[glyph]}
      </svg>
      {iconOnly ? <span className="ds-visually-hidden">{label}</span> : <span className="t-heading-md">{label}</span>}
    </a>
  )
}

export function ThemeToggle({ theme, onChange }: { theme: Theme; onChange: (theme: Theme) => void }) {
  return (
    <div className="ds-toggle" role="group" aria-label="Theme">
      {(['dark', 'light'] as const).map((value) => (
        <button
          key={value}
          type="button"
          aria-pressed={theme === value}
          className={theme === value ? 'is-on' : ''}
          onClick={() => onChange(value)}
        >
          {value === 'dark' ? 'Dark' : 'Light'}
        </button>
      ))}
    </div>
  )
}

export function InspectorBlock({ title, origin, href, children }: { title: string; origin: Origin; href?: string; children: ReactNode }) {
  return (
    <section className="ds-block" aria-label={title}>
      <header>
        <h3 className="t-heading-md">{title}</h3>
        <OriginChip origin={origin} href={href} />
      </header>
      <dl>{children}</dl>
    </section>
  )
}

export function InspectorRow({ label, value, unit, reason }: { label: string; value: string | null; unit?: string; reason?: string }) {
  return (
    <div className="ds-irow">
      <dt className="t-body-sm">{label}</dt>
      <dd>
        {value === null ? (
          <NotConnected compact reason={reason} />
        ) : (
          <>
            <span className="t-value-md">{value}</span>
            {unit ? <span className="t-caption"> {unit}</span> : null}
          </>
        )}
      </dd>
    </div>
  )
}

export type RulerMark = { at: number; level: 2 | 3; label: string }
export type RulerTick = { at: number; label: string }

const at = (fraction: number) => ({ '--at': `${Math.min(1, Math.max(0, fraction)) * 100}%` }) as CSSProperties

/** The replay clock as a scale along the bottom of every view. Positions are fractions of the window (0 to 1).
    To the right of the clock is the forecast horizon: nothing measured exists there, and the dashed frame says so. */
export function ReplayRuler(props: { clock: string | null; now: number; ticks: RulerTick[]; marks: RulerMark[]; windowLabel: string; aheadLabel: string }) {
  const { clock, now, ticks, marks, windowLabel, aheadLabel } = props
  return (
    <section className="ds-ruler" aria-label="Replay clock">
      <div className="ds-ruler-head">
        <h2 className="t-heading-md">Replay clock</h2>
        <span className="t-caption">{windowLabel}</span>
      </div>
      <div className="ds-ruler-track">
        <div className="ds-ruler-scale" />
        <div className="ds-ruler-ahead" style={at(now)}><span className="t-caption">{aheadLabel}</span></div>
        {marks.map((mark) => (
          <span key={`${mark.at}-${mark.level}`} className={`ds-ruler-mark ds-ruler-mark--l${mark.level}`} style={at(mark.at)} title={mark.label}>
            <Glyph size={14}>{LEVEL_GLYPH[mark.level]}</Glyph>
            <span className="ds-visually-hidden">{mark.label}</span>
          </span>
        ))}
        {ticks.map((tick) => (
          <span key={tick.at} className="ds-ruler-tick t-value-sm" style={at(tick.at)}>{tick.label}</span>
        ))}
        <div className="ds-ruler-now" style={at(now)}><span className="t-value-sm">{clock ?? 'no replay clock'}</span></div>
      </div>
    </section>
  )
}
