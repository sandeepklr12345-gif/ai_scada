import { useEffect, useRef, useState } from 'react'
import type { ReactNode } from 'react'
import {
  ChartFrame, ConnectionPill, DecisionCard, DecisionRow, DecisionRowHeader, InspectorBlock, InspectorRow, LaneLabel,
  NavRailItem, NotConnected, OriginChip, QualityBadge, Readout, ReadinessChip, ReplayBanner, ReplayRuler, SeverityBadge,
  SourceBadge, ThemeToggle,
} from './components'
import type { DecisionEvent } from './components'
import { colorTokens, radiusTokens, spacingTokens, typeStyles } from './tokens.generated'
import { applyTheme, initialTheme } from './theme'
import type { Theme } from './theme'
import './gallery.css'
import { WorkspacePreview } from './WorkspacePreview'

/* Development-only page (#/design). Everything numeric below is a placeholder, labelled as such; this file is
   not included in the production build, so no sample value can ship. */

const SAMPLE_TAG = 'DESIGN SAMPLE, NOT DATA'

const SAMPLE_EVENTS: (DecisionEvent & { level: 2 | 3 })[] = [
  { time: '2026-11-25 10:14', level: 3, action: 'HUMAN_ONLY', reason: 'Sample reason text for a Level 3 event.', status: 'SAMPLE' },
  { time: '2026-11-25 10:12', level: 2, action: 'APPROVAL_REQUIRED', reason: 'Sample reason text for a Level 2 event.', status: 'SAMPLE' },
]

function Section({ title, note, children }: { title: string; note?: string; children: ReactNode }) {
  return (
    <section className="ds-g-section">
      <header>
        <h2 className="t-heading-lg">{title}</h2>
        {note ? <span className="t-caption">{note}</span> : null}
      </header>
      {children}
    </section>
  )
}

function Swatch({ name, theme }: { name: string; theme: Theme }) {
  const variable = `--color-${name.replace(/\//g, '-')}`
  const hex = useRef<HTMLSpanElement>(null)
  useEffect(() => {
    // Reads the resolved value from the document, which the theme handler has already updated.
    if (hex.current) hex.current.textContent = getComputedStyle(document.documentElement).getPropertyValue(variable).trim()
  }, [variable, theme])
  return (
    <div className="ds-g-swatch">
      <span className="ds-g-chip" style={{ background: `var(${variable})` }} />
      <span className="t-value-sm">{name}</span>
      <span ref={hex} className="t-value-sm ds-muted" />
    </div>
  )
}

const X = (i: number) => 30 + i * 28
const measured = Array.from({ length: 24 }, (_, i) => 120 - 40 * Math.sin(i / 3.2) - i * 0.8)
const path = (ys: number[], dx = 0) => ys.map((y, i) => `${X(i + dx)},${y}`).join(' ')

function TrendSample() {
  const f2 = measured.map((y, i) => y + (i % 3) - 1)
  const f10 = measured.map((y, i) => y + 4 * Math.sin(i))
  const f30 = measured.map((y, i) => y + 9 * Math.cos(i / 2))
  return (
    <svg viewBox="0 0 720 240" role="img" aria-label={`Trend frame, ${SAMPLE_TAG}`}>
      {[40, 80, 120, 160, 200].map((y) => <line key={y} x1="30" x2="700" y1={y} y2={y} style={{ stroke: 'var(--color-border-subtle)' }} />)}
      {[30, 142, 254, 366, 478, 590, 702].map((x) => <text key={x} x={x - 14} y="228" className="ds-g-tick">{`t${(x - 30) / 112}`}</text>)}
      <polyline points={path(f30)} fill="none" strokeWidth="2" strokeDasharray="2 3" style={{ stroke: 'var(--color-series-forecast)' }} />
      <polyline points={path(f10)} fill="none" strokeWidth="2" strokeDasharray="6 3" style={{ stroke: 'var(--color-series-forecast)' }} />
      <polyline points={path(f2)} fill="none" strokeWidth="1.2" style={{ stroke: 'var(--color-series-forecast)' }} />
      <polyline points={path(measured)} fill="none" strokeWidth="2.4" style={{ stroke: 'var(--color-series-measured)' }} />
      <text x="36" y="22" className="ds-g-tag">{SAMPLE_TAG}</text>
    </svg>
  )
}

function ResidualSample() {
  const r = Array.from({ length: 24 }, (_, i) => 18 * Math.sin(i / 2.4))
  return (
    <svg viewBox="0 0 720 240" role="img" aria-label={`Residual frame, ${SAMPLE_TAG}`}>
      <line x1="30" x2="700" y1="120" y2="120" strokeWidth="1.4" style={{ stroke: 'var(--color-border-strong)' }} />
      {r.map((v, i) => (
        <rect key={i} x={X(i) - 7} y={v >= 0 ? 120 - v * 3 : 120} width="14" height={Math.abs(v) * 3} style={{ fill: 'var(--color-series-residual)' }} />
      ))}
      <text x="36" y="22" className="ds-g-tag">{SAMPLE_TAG}</text>
    </svg>
  )
}

export default function Gallery() {
  const [theme, setTheme] = useState<Theme>(initialTheme)
  const choose = (next: Theme) => {
    applyTheme(next)
    setTheme(next)
  }

  if (window.location.hash === '#/design/workspace') return <WorkspacePreview theme={theme} choose={choose} />

  return (
    <div className="ds-g-root">
      <ReplayBanner text="Historical replay. Values come from stored files, not from a live plant." fields={[{ label: 'Replay clock', value: 'sample time' }, { label: 'Run', value: null }]} />
      <header className="ds-g-head">
        <div>
          <h1 className="t-heading-xl">AI-SCADA design system gallery</h1>
          <a href="#/design/workspace">Preview the Explorer and Operator workspace</a>
          <p className="t-body-sm ds-muted">Development only. Every value on this page is a placeholder: {SAMPLE_TAG}.</p>
        </div>
        <ThemeToggle theme={theme} onChange={choose} />
      </header>

      <main className="ds-g-main">
        <Section title="Colour tokens" note={`${colorTokens.length} tokens, ${theme} theme`}>
          <div className="ds-g-swatches">{colorTokens.map((name) => <Swatch key={name} name={name} theme={theme} />)}</div>
        </Section>

        <Section title="Type scale" note="Bahnschrift or the system UI font; tabular numerals; monospace only for raw tag names">
          <div className="ds-g-types">
            {Object.entries(typeStyles).map(([name, use]) => (
              <div key={name} className="ds-g-type">
                <span className="t-value-sm ds-muted">{name}</span>
                <span className={`t-${name}`}>{name.startsWith('readout') || name.startsWith('value') ? '600.00 MW  0123456789' : 'Steam pressure and flue gas oxygen'}</span>
                <span className="t-caption ds-muted">{use}</span>
              </div>
            ))}
          </div>
        </Section>

        <Section title="Spacing and radius">
          <div className="ds-g-scale">
            {Object.entries(spacingTokens).map(([k, v]) => (
              <span key={k} className="ds-g-space"><i style={{ width: v, height: v }} /><span className="t-value-sm">{k} {v}</span></span>
            ))}
            {Object.entries(radiusTokens).map(([k, v]) => (
              <span key={k} className="ds-g-space"><i className="ds-g-r" style={{ borderRadius: Math.min(v, 14) }} /><span className="t-value-sm">{k} {v}</span></span>
            ))}
          </div>
        </Section>

        <Section title="Marks that carry meaning without colour">
          <div className="ds-g-row">
            <OriginChip origin="MEASURED" /><OriginChip origin="DERIVED" href="#/design" /><OriginChip origin="CONTEXT" /><OriginChip origin="STATUS" /><OriginChip origin="SIMULATED" />
          </div>
          <div className="ds-g-row"><SeverityBadge level={1} /><SeverityBadge level={2} /><SeverityBadge level={3} /></div>
          <div className="ds-g-row">
            <ReadinessChip ready /><ReadinessChip ready={false} />
            <QualityBadge>Sample quality flag in plain language</QualityBadge>
            <NotConnected reason="no source for this value" />
          </div>
          <div className="ds-g-row"><SourceBadge source="layer2" /><SourceBadge source="layer1" /><SourceBadge source="elia" /></div>
          <div className="ds-g-row">
            <ConnectionPill label="API" state="online" /><ConnectionPill label="DB" state="not-connected" note="replay" />
            <ConnectionPill label="Replay feed" state="updating" /><ConnectionPill label="Replay feed" state="idle" note="no new row in 3 min" /><ConnectionPill label="API" state="checking" />
          </div>
        </Section>

        <Section title="Readouts" note={SAMPLE_TAG}>
          <div className="ds-g-three">
            <Readout label="Output power" value="000.0" unit="MW" origin="MEASURED" time="sample time" scale={{ min: '0', max: '600', fraction: 0.55 }} />
            <Readout label="Forecast, 10 min" value="000.0" unit="MW" origin="DERIVED" time="sample time" />
            <Readout label="Condenser vacuum" value={null} unit="" origin="MEASURED" time={null} reason="no such tag in the 600 MW data" />
          </div>
        </Section>

        <Section title="Chart frames" note={SAMPLE_TAG}>
          <div className="ds-g-two">
            <ChartFrame title="Measured power and forecasts" unit="MW" connected legend={
              <>
                <span><OriginChip origin="MEASURED" /> solid</span>
                <span><OriginChip origin="DERIVED" /> 2 min thin, 10 min dashed, 30 min dotted</span>
              </>
            }><TrendSample /></ChartFrame>
            <ChartFrame title="Residual (measured minus forecast)" unit="MW" connected legend={<span><OriginChip origin="DERIVED" /> bars, zero line</span>}><ResidualSample /></ChartFrame>
            <ChartFrame title="Steam temperature" unit="°C" connected={false} reason="latest value only, no history stored" />
          </div>
        </Section>

        <Section title="Decision log and card" note={SAMPLE_TAG}>
          <div className="ds-g-table" role="table" aria-label="Decision log sample">
            <DecisionRowHeader />
            <DecisionRow event={SAMPLE_EVENTS[0]} selected />
            <DecisionRow event={SAMPLE_EVENTS[1]} />
          </div>
          <div className="ds-g-row ds-g-top">
            <DecisionCard event={SAMPLE_EVENTS[0]} runHref="#/design" />
            <DecisionCard event={SAMPLE_EVENTS[1]} runHref="#/design" arrived />
            <DecisionCard event={null} runHref="#/design" />
          </div>
        </Section>

        <Section title="Replay ruler" note={SAMPLE_TAG}>
          <ReplayRuler
            clock="sample time" now={2 / 3} windowLabel="60 min back, 30 min ahead" aheadLabel="forecast horizon · nothing measured here"
            ticks={[0, 1, 2, 3, 4, 5, 7, 8, 9].map((i) => ({ at: (i * 10) / 90, label: i < 6 ? `-${60 - i * 10}` : `+${(i - 6) * 10}` }))}
            marks={[{ at: 0.22, level: 2, label: 'Sample Level 2 event' }, { at: 0.55, level: 3, label: 'Sample Level 3 event' }]}
          />
        </Section>

        <Section title="Navigation, inspector">
          <div className="ds-g-row ds-g-top">
            <nav className="ds-g-rail" aria-label="Rail, expanded">
              <LaneLabel>Layer 2 · 600 MW replay</LaneLabel>
              <NavRailItem label="Plant Overview" glyph="plant" active /><NavRailItem label="Load Forecast" glyph="forecast" />
              <NavRailItem label="Alarms and Decisions" glyph="alarms" /><NavRailItem label="Sensor Cards" glyph="cards" />
              <LaneLabel>Simulated plant</LaneLabel><NavRailItem label="Controls" glyph="controls" /><NavRailItem label="Trends" glyph="trends" />
              <LaneLabel>Other sources</LaneLabel><NavRailItem label="Outage Risk" glyph="outage" /><NavRailItem label="Lineage" glyph="lineage" />
            </nav>
            <nav className="ds-g-rail ds-g-rail--icons" aria-label="Rail, icons only">
              <NavRailItem label="Plant Overview" glyph="plant" active iconOnly /><NavRailItem label="Load Forecast" glyph="forecast" iconOnly />
              <NavRailItem label="Alarms and Decisions" glyph="alarms" iconOnly /><NavRailItem label="Sensor Cards" glyph="cards" iconOnly />
              <NavRailItem label="Controls" glyph="controls" iconOnly /><NavRailItem label="Trends" glyph="trends" iconOnly /><NavRailItem label="Outage Risk" glyph="outage" iconOnly /><NavRailItem label="Lineage" glyph="lineage" iconOnly />
            </nav>
            <div className="ds-g-inspector">
              <InspectorBlock title="Measured" origin="MEASURED">
                <InspectorRow label="Power output" value="000.0" unit="MW" />
                <InspectorRow label="Tag" value="Power output" />
              </InspectorBlock>
              <InspectorBlock title="Derived" origin="DERIVED" href="#/design">
                <InspectorRow label="Forecast, 10 min" value="000.0" unit="MW" />
                <InspectorRow label="Interval" value={null} reason="the models have none" />
              </InspectorBlock>
              <InspectorBlock title="Residual" origin="DERIVED">
                <InspectorRow label="Measured minus forecast" value={null} reason="not available" />
              </InspectorBlock>
            </div>
          </div>
        </Section>
      </main>
    </div>
  )
}
