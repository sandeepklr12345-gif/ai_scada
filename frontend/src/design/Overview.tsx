import { useState } from 'react'
import type { KeyboardEvent, ReactNode } from 'react'
import {
  DecisionCard, InspectorBlock, InspectorRow, LaneLabel, NavRailItem, Readout, ReplayBanner, ReplayRuler, Sheet, SourceBadge, ThemeToggle,
} from './components'
import type { DecisionEvent, RulerMark, RulerTick } from './components'
import { applyTheme, initialTheme } from './theme'
import type { Theme } from './theme'
import './overview.css'

/* Development-only prototype of the Plant Overview in the "drawing sheet" direction (#/design/overview).
   Every number is a placeholder and is labelled as such; this file is not in the production build.
   In the app the 3D plant is the hero of this sheet; this 2D drawing is the fallback and the model for the 3D labels. */

const SAMPLE = 'DESIGN SAMPLE, NOT DATA'

type Id = 'boiler' | 'turbine' | 'generator' | 'condenser'
const NAMES: Record<Id, string> = { boiler: 'Boiler', turbine: 'Turbine', generator: 'Generator', condenser: 'Condenser' }

const EVENT: DecisionEvent = { time: 'sample time', level: 2, action: 'APPROVAL_REQUIRED', reason: 'Sample reason text for a Level 2 event.', status: 'SAMPLE' }

const TICKS: RulerTick[] = [0, 1, 2, 3, 4, 5, 7, 8, 9].map((i) => ({ at: (i * 10) / 90, label: i < 6 ? `-${60 - i * 10}` : `+${(i - 6) * 10}` }))
const MARKS: RulerMark[] = [
  { at: 0.22, level: 2, label: 'Sample Level 2 event' },
  { at: 0.41, level: 2, label: 'Sample Level 2 event' },
  { at: 0.55, level: 3, label: 'Sample Level 3 event' },
]

const INSPECT: Record<Id, { measured: [string, string | null, string?][]; derived: [string, string | null, string?][] }> = {
  boiler: { measured: [['Main steam pressure', '000.0', 'bar'], ['Main steam temperature', '000.0', '°C']], derived: [['Derived values', null, 'none for this equipment']] },
  turbine: { measured: [['Turbine speed', null, 'no tag in the 600 MW data']], derived: [['Derived values', null, 'none for this equipment']] },
  generator: {
    measured: [['Power output', '000.0', 'MW']],
    derived: [['Forecast, 2 min', '000.0', 'MW'], ['Forecast, 10 min', '000.0', 'MW'], ['Forecast, 30 min', '000.0', 'MW'], ['Interval', null, 'the models have none']],
  },
  condenser: { measured: [['Condenser vacuum', null, 'no tag in the 600 MW data']], derived: [['Derived values', null, 'none for this equipment']] },
}

function hex(x: number, y: number, r: number) {
  return Array.from({ length: 6 }, (_, i) => `${(x + r * Math.cos((i * Math.PI) / 3)).toFixed(1)},${(y + r * Math.sin((i * Math.PI) / 3)).toFixed(1)}`).join(' ')
}

type Kind = 'measured' | 'derived' | 'none'

/** An instrument bubble on a stub, with its value and caption. Circle = measured, hexagon = computed, dashed = no source. */
function Tap(props: { x: number; y: number; kind: Kind; letter: string; value: string | null; unit?: string; caption: string; to: [number, number] }) {
  const { x, y, kind, letter, value, unit, caption, to } = props
  const dashed = kind !== 'measured'
  return (
    <g>
      <line className={`ov-stub${dashed ? ' ov-stub--dash' : ''}`} x1={x} y1={y + (to[1] > y ? 13 : -13)} x2={to[0]} y2={to[1]} />
      {kind === 'derived' ? (
        <polygon className="ov-bub ov-bub--derived" points={hex(x, y, 15)} />
      ) : (
        <circle className={`ov-bub${kind === 'none' ? ' ov-bub--none' : ''}`} cx={x} cy={y} r={13} />
      )}
      <text className={`ov-bub-t${kind === 'none' ? ' ov-bub-t--none' : ''}`} x={x} y={y}>{letter}</text>
      {value === null ? (
        <text className="ov-val--none" x={x + 22} y={y - 2}>NOT CONNECTED</text>
      ) : (
        <text className="ov-val" x={x + 22} y={y - 2}>
          {value}
          {unit ? <tspan className="ov-lab" dx="4">{unit}</tspan> : null}
        </text>
      )}
      <text className="ov-lab" x={x + 22} y={y + 12}>{caption}</text>
    </g>
  )
}

function Equipment({ id, selected, onSelect, children }: { id: Id; selected: boolean; onSelect: (id: Id) => void; children: ReactNode }) {
  const onKey = (event: KeyboardEvent<SVGGElement>) => {
    if (event.key === 'Enter' || event.key === ' ') {
      event.preventDefault()
      onSelect(id)
    }
  }
  return (
    <g className="ov-hit" role="button" tabIndex={0} aria-pressed={selected} aria-label={`${NAMES[id]}, show its readings`} onClick={() => onSelect(id)} onKeyDown={onKey}>
      {children}
    </g>
  )
}

function Drawing({ selected, onSelect }: { selected: Id; onSelect: (id: Id) => void }) {
  const cls = (id: Id) => `ov-eq${selected === id ? ' ov-eq--sel' : ''}`
  return (
    <svg viewBox="0 0 1000 440" role="group" aria-label={`Plant drawing, ${SAMPLE}`}>
      <defs>
        {(['steam', 'feed', 'cool', 'coal', 'grid'] as const).map((k) => (
          <marker key={k} id={`ov-arrow-${k}`} viewBox="0 0 10 10" refX="8" refY="5" markerWidth="7" markerHeight="7" orient="auto-start-reverse">
            <path d="M1 1 9 5 1 9z" fill="context-stroke" />
          </marker>
        ))}
      </defs>

      {/* fuel and flue */}
      <path className="ov-eq ov-eq--static" d="M30 140h76v62l-38 38-38-38z" />
      <text className="ov-lab" x="68" y="262" textAnchor="middle">COAL BUNKER</text>
      <path className="ov-line ov-line--coal" d="M68 240V275H130" markerEnd="url(#ov-arrow-coal)" />
      <rect className="ov-eq ov-eq--static" x="130" y="250" width="70" height="50" />
      <text className="ov-lab" x="165" y="318" textAnchor="middle">MILL</text>
      <path className="ov-line ov-line--coal" d="M200 275H230" markerEnd="url(#ov-arrow-coal)" />
      <path className="ov-line ov-line--flue" d="M380 270H430" />
      <polygon className="ov-eq ov-eq--static" points="418,150 442,150 446,270 414,270" />
      <text className="ov-lab" x="430" y="142" textAnchor="middle">STACK</text>
      <text className="ov-lab" x="386" y="290">FLUE GAS</text>

      {/* steam path */}
      <path className="ov-line ov-line--steam" d="M305 88V56H545V158" markerEnd="url(#ov-arrow-steam)" />
      <text className="ov-lab" x="392" y="76">MAIN STEAM</text>
      <path className="ov-line ov-line--steam" d="M690 216V290" markerEnd="url(#ov-arrow-steam)" />
      <text className="ov-lab" x="698" y="256">EXHAUST</text>

      <Equipment id="boiler" selected={selected === 'boiler'} onSelect={onSelect}>
        <rect className={cls('boiler')} x="230" y="70" width="150" height="250" />
        <circle className="ov-eq ov-eq--static" cx="305" cy="112" r="24" />
        <text className="ov-name" x="305" y="210" textAnchor="middle">BOILER</text>
      </Equipment>

      <Equipment id="turbine" selected={selected === 'turbine'} onSelect={onSelect}>
        <polygon className={cls('turbine')} points="520,165 710,140 710,220 520,195" />
        <line className="ov-eq ov-eq--static" x1="583" y1="157" x2="583" y2="203" />
        <line className="ov-eq ov-eq--static" x1="646" y1="148" x2="646" y2="212" />
        <text className="ov-lab" x="551" y="184" textAnchor="middle">HP</text>
        <text className="ov-lab" x="614" y="184" textAnchor="middle">IP</text>
        <text className="ov-lab" x="678" y="184" textAnchor="middle">LP</text>
        <text className="ov-name" x="585" y="242" textAnchor="middle">TURBINE</text>
      </Equipment>

      <line className="ov-shaft" x1="710" y1="180" x2="756" y2="180" />

      <Equipment id="generator" selected={selected === 'generator'} onSelect={onSelect}>
        <circle className={cls('generator')} cx="800" cy="180" r="44" />
        <text className="ov-bub-t" x="800" y="180" style={{ fontSize: 22 }}>G</text>
        <text className="ov-name" x="800" y="246" textAnchor="middle">GENERATOR</text>
      </Equipment>
      <path className="ov-line ov-line--grid" d="M844 180H940" markerEnd="url(#ov-arrow-grid)" />
      <text className="ov-lab" x="892" y="172" textAnchor="middle">TO GRID</text>

      <Equipment id="condenser" selected={selected === 'condenser'} onSelect={onSelect}>
        <rect className={cls('condenser')} x="620" y="290" width="140" height="60" />
        <text className="ov-name" x="690" y="324" textAnchor="middle">CONDENSER</text>
      </Equipment>

      {/* feedwater loop */}
      <path className="ov-line ov-line--feed" d="M640 350V396H305V320" markerEnd="url(#ov-arrow-feed)" />
      <circle className="ov-eq" cx="470" cy="396" r="14" />
      <path className="ov-eq ov-eq--static" d="M463 389 479 396 463 403z" />
      <text className="ov-lab" x="470" y="418" textAnchor="middle">FEED PUMP</text>
      <text className="ov-lab" x="330" y="388">FEEDWATER</text>

      {/* cooling loop */}
      <path className="ov-line ov-line--cool" d="M760 305H858" markerEnd="url(#ov-arrow-cool)" />
      <path className="ov-line ov-line--cool" d="M868 345H760" markerEnd="url(#ov-arrow-cool)" />
      <polygon className="ov-eq ov-eq--static" points="856,290 954,290 936,372 874,372" />
      <text className="ov-lab" x="905" y="392" textAnchor="middle">COOLING TOWER</text>
      <text className="ov-lab" x="772" y="298">COOLING WATER</text>

      {/* instruments */}
      <Tap x={360} y={20} kind="measured" letter="P" value="000.0" unit="bar" caption="STEAM PRESSURE" to={[360, 56]} />
      <Tap x={500} y={20} kind="measured" letter="T" value="000.0" unit="°C" caption="STEAM TEMPERATURE" to={[500, 56]} />
      <Tap x={620} y={98} kind="none" letter="S" value={null} caption="TURBINE SPEED · no tag" to={[620, 152]} />
      <Tap x={800} y={40} kind="derived" letter="J" value="000.0" unit="MW" caption="FORECAST +10 MIN" to={[800, 83]} />
      <Tap x={800} y={96} kind="measured" letter="J" value="000.0" unit="MW" caption="GENERATOR POWER" to={[800, 136]} />
      <Tap x={380} y={336} kind="measured" letter="F" value="000.0" unit="t/h" caption="FEEDWATER FLOW" to={[380, 396]} />
      <Tap x={670} y={374} kind="none" letter="P" value={null} caption="CONDENSER VACUUM · no tag" to={[670, 350]} />
      <Tap x={872} y={238} kind="none" letter="T" value={null} caption="WATER TEMP · no tag" to={[878, 290]} />
    </svg>
  )
}

export default function Overview() {
  const [theme, setTheme] = useState<Theme>(initialTheme)
  const [selected, setSelected] = useState<Id>('generator')
  const choose = (next: Theme) => {
    applyTheme(next)
    setTheme(next)
  }
  const info = INSPECT[selected]

  return (
    <div className="ov-root">
      <ReplayBanner
        text="Historical replay. Values come from stored files, not from a live plant."
        fields={[{ label: 'Replay clock', value: 'sample time' }, { label: 'Run', value: null }]}
      >
        <ThemeToggle theme={theme} onChange={choose} />
      </ReplayBanner>

      <div className="ov-body">
        <nav className="ov-rail" aria-label="Views">
          <LaneLabel>Layer 2 · 600 MW replay</LaneLabel>
          <NavRailItem label="Plant Overview" glyph="plant" active href="#/design/overview" />
          <NavRailItem label="Load Forecast" glyph="forecast" />
          <NavRailItem label="Alarms and Decisions" glyph="alarms" />
          <NavRailItem label="Sensor Cards" glyph="cards" />
          <LaneLabel>Layer 1 · Lab node</LaneLabel>
          <NavRailItem label="Live Sensor" glyph="live" />
          <LaneLabel>Other sources</LaneLabel>
          <NavRailItem label="Outage Risk" glyph="outage" />
          <NavRailItem label="Lineage" glyph="lineage" />
        </nav>

        <main className="ov-sheet">
          <Sheet
            title="Plant overview"
            meta={
              <div className="ov-meta">
                <SourceBadge source="layer2" />
                <div className="ds-toggle" role="radiogroup" aria-label="View">
                  <button type="button" role="radio" aria-checked="false" aria-disabled="true" title="The 3D plant is the hero of this sheet in the app. Not in this prototype.">3D plant</button>
                  <button type="button" role="radio" aria-checked="true" className="is-on">2D drawing</button>
                </div>
              </div>
            }
          >
            <div className="ov-draw">
              <span className="ov-stamp t-chip">{SAMPLE}</span>
              <Drawing selected={selected} onSelect={setSelected} />
            </div>
            <div className="ov-readouts">
              <Readout label="Generator power" value="000.0" unit="MW" origin="MEASURED" time="sample time" scale={{ min: '0', max: '600', fraction: 0.55 }} />
              <Readout label="Forecast, 10 min" value="000.0" unit="MW" origin="DERIVED" time="sample time" />
              <Readout label="Condenser vacuum" value={null} unit="" origin="MEASURED" time={null} reason="no such tag in the 600 MW data" />
            </div>
          </Sheet>
        </main>

        <aside className="ov-inspector" aria-label="Equipment inspector">
          <DecisionCard event={EVENT} runHref="#/design" arrived />
          <h2 className="t-heading-lg">{NAMES[selected]}</h2>
          <InspectorBlock title="Measured" origin="MEASURED">
            {info.measured.map(([label, value, note]) => (
              <InspectorRow key={label} label={label} value={value} unit={value === null ? undefined : note} reason={value === null ? note : undefined} />
            ))}
          </InspectorBlock>
          <InspectorBlock title="Derived" origin="DERIVED" href="#/design">
            {info.derived.map(([label, value, note]) => (
              <InspectorRow key={label} label={label} value={value} unit={value === null ? undefined : note} reason={value === null ? note : undefined} />
            ))}
          </InspectorBlock>
          <InspectorBlock title="Lineage" origin="CONTEXT">
            <InspectorRow label="Source file" value={null} reason="shown from the lineage route" />
          </InspectorBlock>
        </aside>
      </div>

      <ReplayRuler clock="sample time" now={60 / 90} ticks={TICKS} marks={MARKS} windowLabel={`60 min back, 30 min ahead · ${SAMPLE}`} aheadLabel="forecast horizon · nothing measured here" />
    </div>
  )
}
