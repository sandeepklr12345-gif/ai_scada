import type { ReactNode } from 'react'
import type { Theme } from './theme'
import './tokens.css'
import './components.css'

/* Presentational components of the redesign. They hold no data and make no requests: callers pass values in.
   A missing value is passed as null and shown as NotConnected, never as an empty box or a zero. */

export type Origin = 'MEASURED' | 'DERIVED' | 'CONTEXT' | 'STATUS'

const ORIGIN_HELP: Record<Origin, string> = {
  MEASURED: 'Measured: a stored plant value, replayed',
  DERIVED: 'Derived: computed by a model or rule',
  CONTEXT: 'Context: background information',
  STATUS: 'Status: a state such as READY or NOT READY',
}

function Glyph({ children }: { children: ReactNode }) {
  return (
    <svg className="ds-glyph" viewBox="0 0 10 10" width="10" height="10" aria-hidden="true" focusable="false">
      {children}
    </svg>
  )
}

const ORIGIN_GLYPH: Record<Origin, ReactNode> = {
  MEASURED: <rect x="1.5" y="1.5" width="7" height="7" fill="currentColor" />,
  DERIVED: <polygon points="5,0.8 9.2,5 5,9.2 0.8,5" fill="currentColor" />,
  CONTEXT: <circle cx="5" cy="5" r="3.2" fill="none" stroke="currentColor" strokeWidth="1.4" />,
  STATUS: <circle cx="5" cy="5" r="3.4" fill="currentColor" />,
}

/** Origin of a value. Text plus a distinct shape and outline, so it reads without colour. A DERIVED chip with an href links to its run. */
export function OriginChip({ origin, href }: { origin: Origin; href?: string }) {
  const className = `ds-chip ds-chip--${origin.toLowerCase()}`
  const body = (
    <>
      <Glyph>{ORIGIN_GLYPH[origin]}</Glyph>
      <span>{origin}</span>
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

export type Source = 'layer2' | 'layer1' | 'elia'

const SOURCE_TEXT: Record<Source, string> = {
  layer2: 'LAYER 2 · 600 MW REPLAY · historical',
  layer1: 'LAYER 1 · LAB NODE · not plant data',
  elia: 'ELIA FLEET · research only · not the 600 MW unit',
}

export function SourceBadge({ source }: { source: Source }) {
  return <span className={`ds-source ds-source--${source}`}>{SOURCE_TEXT[source]}</span>
}

export type ConnectionState = 'online' | 'not-connected' | 'checking'

const CONNECTION_TEXT: Record<ConnectionState, string> = {
  online: 'ONLINE',
  'not-connected': 'NOT CONNECTED',
  checking: 'CHECKING',
}

const CONNECTION_GLYPH: Record<ConnectionState, ReactNode> = {
  online: <circle cx="5" cy="5" r="3.4" fill="currentColor" />,
  'not-connected': <circle cx="5" cy="5" r="3.2" fill="none" stroke="currentColor" strokeWidth="1.4" strokeDasharray="2 1.6" />,
  checking: <path d="M5 1.6a3.4 3.4 0 1 1-3.4 3.4" fill="none" stroke="currentColor" strokeWidth="1.4" />,
}

export function ConnectionPill({ label, state, note }: { label: string; state: ConnectionState; note?: string }) {
  return (
    <span className={`ds-pill ds-pill--${state}`} title={note}>
      <Glyph>{CONNECTION_GLYPH[state]}</Glyph>
      <span className="ds-pill-label">{label}</span>
      <strong>{CONNECTION_TEXT[state]}</strong>
      {note ? <small>{note}</small> : null}
    </span>
  )
}

/** Fixed strip on every view. The text comes from GET /contract/banner; this component does not invent it. */
export function ReplayBanner({ text }: { text: string }) {
  return (
    <div className="ds-banner" role="note">
      <OriginChip origin="CONTEXT" />
      <span>{text}</span>
    </div>
  )
}

export function ReadinessChip({ ready }: { ready: boolean }) {
  return (
    <span className={`ds-readiness ${ready ? 'ds-readiness--ready' : 'ds-readiness--not-ready'}`}>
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
    <span className={`ds-severity ds-severity--l${level}`}>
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
      <strong>NOT CONNECTED</strong>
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

export function KpiTile(props: { label: string; value: string | null; unit: string; origin: Origin; time: string | null; reason?: string }) {
  const { label, value, unit, origin, time, reason } = props
  return (
    <article className={`ds-kpi${value === null ? ' ds-kpi--empty' : ''}`}>
      <header>
        <span className="t-label-md">{label}</span>
        {value === null ? null : <OriginChip origin={origin} />}
      </header>
      {value === null ? (
        <NotConnected reason={reason} />
      ) : (
        <p className="ds-kpi-value">
          <span className="t-kpi">{value}</span>
          <span className="t-caption">{unit}</span>
        </p>
      )}
      <footer className="t-value-sm">{value === null || time === null ? 'no replay time' : time}</footer>
    </article>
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

export type DecisionEvent = {
  time: string
  level: 2 | 3
  action: string
  reason: string
  status: string
}

/** One row of the decision log. Tag, value-versus-limit and acknowledgement have no source and say so. */
export function DecisionRow({ event, selected = false }: { event: DecisionEvent; selected?: boolean }) {
  return (
    <div className={`ds-row${selected ? ' ds-row--selected' : ''}`} role="row" tabIndex={0}>
      <span className="t-value-sm" role="cell">{event.time}</span>
      <span role="cell"><SeverityBadge level={event.level} /></span>
      <span className="t-value-sm" role="cell">{event.action}</span>
      <span className="t-body-md ds-row-reason" role="cell">{event.reason}</span>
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

export function DecisionCard({ event, runHref }: { event: DecisionEvent; runHref: string }) {
  return (
    <section className="ds-card" aria-label="Latest decision">
      <header>
        <SeverityBadge level={event.level} />
        <OriginChip origin="DERIVED" href={runHref} />
      </header>
      <p className="t-value-lg">{event.action}</p>
      <p className="t-body-md">{event.reason}</p>
      <p className="t-value-sm ds-muted">{event.time} · replay clock</p>
      <div className="ds-card-actions">
        {['Acknowledge', 'Approve', 'Reject', 'Override'].map((label) => (
          <DisabledAction key={label} label={label} describedBy="ds-no-write" />
        ))}
        <small id="ds-no-write" className="t-caption">Not connected: no write route. Nothing here can change the plant.</small>
      </div>
    </section>
  )
}

export function LaneLabel({ children }: { children: ReactNode }) {
  return <p className="ds-lane t-chip">{children}</p>
}

export type NavGlyph = 'plant' | 'forecast' | 'alarms' | 'cards' | 'live' | 'outage' | 'lineage'

/* 16 px line icons, one per view, drawn with currentColor so they follow the item's state. */
const NAV_GLYPH: Record<NavGlyph, ReactNode> = {
  plant: <path d="M2 13V7l4 2V6l4 2V3h4v10zM2 13h12" />,
  forecast: <path d="M2 13h12M3 10l3-3 2.5 2L13 4M10.5 4H13v2.5" />,
  alarms: <path d="M8 2.5 14 13H2zM8 6.5v3M8 11v.5" />,
  cards: <path d="M2.5 3.5h11v9h-11zM2.5 6.5h11M5 9.5h3" />,
  live: <path d="M1.5 8h3l1.5-4 3 8 1.5-4h4" />,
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

export function NavRailItem({ label, glyph, active = false, iconOnly = false }: { label: string; glyph: NavGlyph; active?: boolean; iconOnly?: boolean }) {
  return (
    <a className={`ds-nav${active ? ' ds-nav--active' : ''}${iconOnly ? ' ds-nav--icon' : ''}`} href="#/design" aria-current={active ? 'page' : undefined} title={label}>
      <svg className="ds-nav-icon" viewBox="0 0 16 16" width="18" height="18" fill="none" stroke="currentColor" strokeWidth="1.5" strokeLinejoin="round" strokeLinecap="round" aria-hidden="true" focusable="false">
        {NAV_GLYPH[glyph]}
      </svg>
      {iconOnly ? <span className="ds-visually-hidden">{label}</span> : <span className="t-heading-md">{label}</span>}
    </a>
  )
}

export function ThemeToggle({ theme, onChange }: { theme: Theme; onChange: (theme: Theme) => void }) {
  return (
    <div className="ds-toggle" role="radiogroup" aria-label="Theme">
      {(['dark', 'light'] as const).map((value) => (
        <button
          key={value}
          type="button"
          role="radio"
          aria-checked={theme === value}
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
