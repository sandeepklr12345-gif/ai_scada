import { useEffect, useMemo, useState } from 'react'
import type { KeyboardEvent as ReactKeyboardEvent, PointerEvent as ReactPointerEvent } from 'react'
import { POLL_SLOW_MS, dataOf } from '../api/client'
import { applyTheme } from '../design/theme'
import type { Theme } from '../design/theme'
import { hrefOf } from '../app/route'
import type { ViewId } from '../app/route'
import { POLL_LOG_MS, simClock, simValue, useSim, useSimState } from '../sim/client'
import type { SimAdvice, SimAlarm, SimHealth, SimHealthMachine, SimSeries, SimState, SimTags } from '../sim/client'
import './home.css'

/* The front page, built on frontend/DESIGN.md for a demo visitor with no plant background. It answers, in this order:
   what is this and what can I do with it, what is the unit doing now, does anything need the operator, and how are the
   machines wearing. Everything else is one link away. */

const NAV: { view: ViewId | 'home'; label: string }[] = [
  { view: 'home', label: 'Home' },
  { view: 'sim-alarms', label: 'Alarms' },
  { view: 'plant', label: 'Plant' },
  { view: 'controls', label: 'Controls' },
  { view: 'trends', label: 'Trends' },
  { view: 'health', label: 'Machine health' },
]
/** The four readings under the chart: the control loop that holds each one, and what it is in plain words. */
const READINGS = [
  { tag: 'steam_pressure', loop: 'pressure', title: 'Steam pressure', gloss: 'Steam leaving the boiler' },
  { tag: 'steam_temperature', loop: 'temperature', title: 'Steam temperature', gloss: 'Steam entering the turbine' },
  { tag: 'condenser_pressure', loop: 'vacuum', title: 'Condenser pressure', gloss: 'Lower means more power per tonne of steam' },
  { tag: 'oxygen', loop: 'oxygen', title: 'Oxygen in the flue gas', gloss: 'Shows whether the coal burns with enough air' },
] as const
const WINDOW_MIN = 30
const POLL_SERIES_MS = 5_000
const SERIES = `series?tags=power,load_target&minutes=${WINDOW_MIN}&points=180`
const YEAR_H = 8_760

type Units = Map<string, { unit: string; title: string }>
type Tone = 'alarm' | 'warn'

function TopBar() {
  const [theme, setTheme] = useState<Theme>(() => (document.documentElement.dataset.theme === 'light' ? 'light' : 'dark'))
  const flip = () => {
    const next: Theme = theme === 'dark' ? 'light' : 'dark'
    applyTheme(next)
    setTheme(next)
  }
  return (
    <header className="dx-top">
      <a className="dx-skip" href="#/home" onClick={(e) => { e.preventDefault(); document.getElementById('dx-title')?.focus() }}>Skip to the plant status</a>
      <a className="dx-brand" href="#/home">AI-SCADA</a>
      <nav className="dx-nav" aria-label="Pages">
        {NAV.map((item) => (
          <a key={item.view} href={item.view === 'home' ? '#/home' : hrefOf(item.view)} aria-current={item.view === 'home' ? 'page' : undefined}>{item.label}</a>
        ))}
      </nav>
      <p className="dx-notice">Simulated plant, not real data</p>
      <button type="button" className="dx-btn" aria-pressed={theme === 'dark'} onClick={flip}>Dark theme</button>
    </header>
  )
}

/** The page title is the unit's state, in words, with the next step when the operator has one. */
function headline(data: SimState): { title: string; lead: string; tone: Tone | null; tag: string | null; next: { href: string; text: string } | null } {
  const power = Math.round(data.tags.power ?? 0)
  const target = Math.round(data.tags.load_target ?? 0)
  switch (data.state) {
    case 'RUNNING':
      return { title: `The unit is making ${power} MW`, lead: Math.abs(power - target) <= 2 ? `That is on its ${target} MW target.` : `It is moving towards its ${target} MW target.`, tone: null, tag: null, next: null }
    case 'STARTING':
      return { title: 'The unit is starting', lead: data.stage ? `Start sequence: ${data.stage.toLowerCase()}.` : 'The start sequence is running.', tone: null, tag: null, next: null }
    case 'STOPPING':
      return { title: 'The unit is stopping', lead: `Load is coming down, now ${power} MW.`, tone: null, tag: null, next: null }
    case 'TRIPPED':
      return { title: 'The unit has tripped', lead: data.first_out ? `A protection took it off the grid. First cause: ${data.first_out.text}.` : 'A protection took it off the grid.', tone: 'alarm', tag: 'Tripped', next: { href: hrefOf('controls'), text: 'Reset and restart in Controls' } }
    default:
      return { title: 'The unit is off the grid', lead: 'It is ready to start.', tone: null, tag: null, next: { href: hrefOf('controls'), text: 'Start it in Controls' } }
  }
}

/** Round axis values: steps of 1, 2, 2.5 or 5 times a power of ten. */
function niceTicks(lo: number, hi: number): number[] {
  const raw = (hi - lo) / 4
  const base = 10 ** Math.floor(Math.log10(raw))
  const step = [1, 2, 2.5, 5, 10].map((m) => m * base).find((s) => s >= raw) ?? raw
  const ticks: number[] = []
  for (let v = Math.ceil(lo / step) * step; v <= hi; v += step) ticks.push(Number(v.toFixed(6)))
  return ticks
}

function PowerChart({ series, live }: { series: SimSeries | null; live: { power: number | undefined; target: number | undefined } }) {
  const [hover, setHover] = useState<number | null>(null)
  const rows = (series?.rows ?? []).filter((row) => typeof row.power === 'number')
  if (rows.length < 2) return <p className="dx-empty">No power history yet. It fills in while the simulator runs.</p>
  const values = rows.flatMap((row) => [row.power, row.load_target]).filter((v): v is number => typeof v === 'number')
  const mid = (Math.max(...values) + Math.min(...values)) / 2
  // At least ±2 % of the level, so sensor noise on a steady unit reads as steady.
  const half = Math.max(((Math.max(...values) - Math.min(...values)) / 2) * 1.25, Math.abs(mid) * 0.02, 5)
  const lo = mid - half
  const hi = mid + half
  const t0 = rows[0].clock_s
  const span = Math.max(rows[rows.length - 1].clock_s - t0, 1)
  const x = (clock: number) => ((clock - t0) / span) * 100
  const y = (value: number) => 100 - ((value - lo) / (hi - lo)) * 100
  const line = (key: 'power' | 'load_target') =>
    rows.map((row, i) => (typeof row[key] === 'number' ? `${i === 0 ? 'M' : 'L'}${x(row.clock_s).toFixed(2)},${y(row[key] as number).toFixed(2)}` : '')).join(' ')
  const last = rows[rows.length - 1]
  const at = hover === null ? null : rows[hover]
  // At rest the readout is the live value, the same number the page title rounds.
  const power = at ? (at.power as number) : live.power ?? (last.power as number)
  const target = at ? at.load_target : live.target ?? last.load_target
  const minutesAgo = at ? Math.round((last.clock_s - at.clock_s) / 60) : 0
  const dot = at ?? last
  const onMove = (e: ReactPointerEvent<HTMLDivElement>) => {
    const box = e.currentTarget.getBoundingClientRect()
    const t = t0 + ((e.clientX - box.left) / box.width) * span
    let best = 0
    rows.forEach((row, i) => { if (Math.abs(row.clock_s - t) < Math.abs(rows[best].clock_s - t)) best = i })
    setHover(best)
  }
  const onKey = (e: ReactKeyboardEvent<HTMLDivElement>) => {
    const step = e.shiftKey ? 30 : 6
    const from = hover ?? rows.length - 1
    const moves: Record<string, number | null> = { ArrowLeft: Math.max(0, from - step), ArrowRight: from + step >= rows.length - 1 ? null : from + step, Home: 0, End: null, Escape: null }
    if (!(e.key in moves)) return
    e.preventDefault()
    setHover(moves[e.key])
  }
  const ticks = niceTicks(lo, hi)
  return (
    <figure className="dx-chart">
      <figcaption className="dx-chart-read">
        <span className="dx-value-xl">{simValue(power, 'MW')}<span className="dx-unit">MW</span></span>
        <span className="dx-small">{at === null || minutesAgo === 0 ? 'now' : `${minutesAgo} min ago`}, target {simValue(target, 'MW')} MW</span>
      </figcaption>
      <div
        className="dx-plot"
        tabIndex={0}
        role="slider"
        aria-label={`Generator power over the last ${WINDOW_MIN} minutes. Arrow keys move back in time.`}
        aria-valuemin={0}
        aria-valuemax={rows.length - 1}
        aria-valuenow={hover ?? rows.length - 1}
        aria-valuetext={`${simValue(power, 'MW')} MW, ${minutesAgo === 0 ? 'now' : `${minutesAgo} minutes ago`}`}
        onPointerMove={onMove}
        onPointerLeave={() => setHover(null)}
        onKeyDown={onKey}
        onBlur={() => setHover(null)}
      >
        <div className="dx-yaxis" aria-hidden="true">
          {ticks.map((tick) => <span key={tick} style={{ top: `${y(tick)}%` }}>{tick}</span>)}
        </div>
        <svg viewBox="0 0 100 100" preserveAspectRatio="none" aria-hidden="true">
          {ticks.map((tick) => <line key={tick} className="dx-grid-line" x1="0" x2="100" y1={y(tick)} y2={y(tick)} />)}
          <path className="dx-line-target" d={line('load_target')} />
          <path className="dx-line-power" d={line('power')} />
          {at !== null ? <line className="dx-cursor" x1={x(at.clock_s)} x2={x(at.clock_s)} y1="0" y2="100" /> : null}
        </svg>
        <span className="dx-dot" style={{ left: `${x(dot.clock_s)}%`, top: `${y(dot.power as number)}%` }} aria-hidden="true" />
      </div>
      <div className="dx-xaxis dx-small" aria-hidden="true">
        <span>{WINDOW_MIN} min ago</span>
        <span className="dx-legend"><i className="dx-key dx-key--power" />Power <i className="dx-key dx-key--target" />Target</span>
        <span>now</span>
      </div>
    </figure>
  )
}

type Need = { key: string; tone: Tone; tag: string; title: string; text: string; href: string; link: string }

const adviceTone = (item: SimAdvice): Tone => (item.level === 'NOW' ? 'alarm' : 'warn')

function needsOf(data: SimState, health: SimHealth | null, units: Units): Need[] {
  const amount = (tag: string, value: number) => {
    const unit = units.get(tag)?.unit ?? ''
    return `${simValue(value, unit) ?? value}${unit ? ` ${unit}` : ''}`
  }
  const alarms: Need[] = data.alarms
    .filter((alarm: SimAlarm) => alarm.state === 'ACTIVE')
    .map((alarm) => ({ key: `a${alarm.id}`, tone: 'alarm', tag: alarm.acknowledged ? 'Alarm' : 'New alarm', title: alarm.text, text: `Now ${amount(alarm.tag, alarm.value)}, limit ${amount(alarm.tag, alarm.limit)}.`, href: hrefOf('sim-alarms'), link: 'See it in Alarms' }))
  const advice: Need[] = (health?.advice ?? [])
    .filter((item: SimAdvice) => item.status === 'OPEN')
    .map((item) => ({ key: `p${item.id}`, tone: adviceTone(item), tag: item.level === 'NOW' ? 'AI proposes service within 7 days' : 'AI proposes service within 30 days', title: item.title, text: `${item.text}.`, href: hrefOf('health'), link: 'Accept or reject in Machine health' }))
  return [...alarms, ...advice]
}

function remaining(machine: SimHealthMachine): string {
  if (machine.state === 'FAILED') return 'Failed, needs repair'
  if (machine.state === 'IN MAINTENANCE') return machine.maintenance_hours_left === null ? 'Being serviced' : `Being serviced, ${machine.maintenance_hours_left} h left`
  const r = machine.estimate?.remaining
  if (!r) return 'No estimate yet'
  if (r.middle >= YEAR_H) return 'More than a year'
  const days = Math.round(r.middle / 24)
  return days < 60 ? `About ${days} days` : `About ${Math.round(days / 30)} months`
}

function toneOf(machine: SimHealthMachine, open: Map<string, Tone>): Tone | null {
  if (machine.state === 'FAILED') return 'alarm'
  return open.get(machine.id) ?? null
}

/** What this is, for a visitor, and the two things worth trying first. Shown whether or not the simulator answers. */
function Intro() {
  return (
    <section className="dx-hero" aria-labelledby="dx-hero-title">
      <div className="dx-hero-inner">
        <h1 id="dx-hero-title" className="dx-display">A power plant you can run, with an AI that watches it wear out</h1>
        <p className="dx-lead">
          This is a 600 MW coal-fired unit running in software. You can start it, change its load, or break it on purpose. An AI follows
          six of its machines as they wear and proposes maintenance before one fails. You decide what to do; the AI never touches the plant.
        </p>
        <div className="dx-actions">
          <a className="dx-btn dx-btn--primary" href={hrefOf('controls')}>Run the plant</a>
          <a className="dx-btn" href={hrefOf('faults')}>Break something</a>
        </div>
      </div>
    </section>
  )
}

export function HomeView() {
  const state = useSimState()
  const health = dataOf(useSim<SimHealth>('health', POLL_LOG_MS)) ?? null
  const tags = dataOf(useSim<SimTags>('tags', POLL_SLOW_MS))
  const series = dataOf(useSim<SimSeries>(SERIES, POLL_SERIES_MS))
  const units: Units = useMemo(() => new Map((tags?.tags ?? []).map((tag) => [tag.id, tag])), [tags])
  useEffect(() => { document.title = 'Home · AI-SCADA' }, [])

  return (
    <div className="dx">
      <TopBar />
      <Intro />
      <main className="dx-main" aria-label="The plant now">
        {state.status !== 'ok' ? (
          <header className="dx-head">
            <h2 id="dx-title" className="dx-h1" tabIndex={-1}>{state.status === 'error' ? 'The plant simulator is not running' : 'Connecting to the plant simulator'}</h2>
            {state.status === 'error' ? (
              <>
                <p className="dx-lead">This page connects by itself as soon as it starts. It tries again every second.</p>
                <p className="dx-meta">To start it, run <code className="dx-mono">python -X utf8 -m scripts.simulator.service</code> in the project folder.</p>
              </>
            ) : null}
          </header>
        ) : (
          <Dashboard data={state.data} health={health} units={units} series={series} />
        )}
      </main>
    </div>
  )
}

function Dashboard({ data, health, units, series }: { data: SimState; health: SimHealth | null; units: Units; series: SimSeries | null }) {
  const head = headline(data)
  const needs = needsOf(data, health, units)
  const open = new Map((health?.advice ?? []).filter((a) => a.status === 'OPEN').map((a) => [a.machine, adviceTone(a)] as const))
  const alarmed = needs.some((need) => need.tone === 'alarm')
  const tone: Tone | null = head.tone ?? (needs.length === 0 ? null : alarmed ? 'alarm' : 'warn')
  const count = needs.length === 0 ? 'Nothing needs the operator.' : `${needs.length === 1 ? 'One thing needs' : `${needs.length} things need`} the operator.`
  const tagText = head.tag ?? (needs.length === 0 ? null : alarmed ? 'Needs the operator now' : 'Needs the operator')
  return (
    <>
      <header className="dx-head">
        {tone && tagText ? <p className={`dx-tag dx-tag--${tone} dx-state-tag`}>{tagText}</p> : null}
        <h2 id="dx-title" className="dx-h1" tabIndex={-1}>{head.title}</h2>
        <p className="dx-lead">
          {head.lead} {count} {head.next ? <a className="dx-link" href={head.next.href}>{head.next.text}</a> : null}
        </p>
        <p className="dx-sr" role="status">{`${head.title}. ${count}`}</p>
        <p className="dx-meta">
          <span>Simulation clock <span className="dx-mono">{simClock(data.clock_s)}</span></span>
          {data.paused ? <span className="dx-tag dx-tag--warn">Paused</span> : data.speed !== 1 ? <span className="dx-tag dx-tag--warn">{data.speed}× real time</span> : null}
          {health?.faults_active || data.faults.length > 0 ? <span className="dx-tag dx-tag--warn">A test fault is injected</span> : null}
        </p>
      </header>

      <div className={`dx-grid${needs.length > 0 || tone ? ' dx-grid--needs' : ''}`}>
        <section className="dx-panel dx-primary" aria-labelledby="dx-power">
          <div className="dx-panel-head">
            <h3 id="dx-power" className="dx-h3">Generator power</h3>
            <a className="dx-link" href={hrefOf('trends')}>All trends</a>
          </div>
          <PowerChart series={series} live={{ power: data.tags.power, target: data.tags.load_target }} />
          <dl className="dx-readings">
            {READINGS.map((reading) => {
              const unit = units.get(reading.tag)?.unit ?? ''
              const value = simValue(data.tags[reading.tag], unit)
              if (value === null) return null
              const setpoint = data.loops.find((loop) => loop.id === reading.loop)?.setpoint
              return (
                <div key={reading.tag}>
                  <dt>{reading.title}</dt>
                  <dd>
                    <span className="dx-value">{value}</span><span className="dx-unit">{unit}</span>
                    <span className="dx-hint">{setpoint === undefined ? reading.gloss : `Held at ${simValue(setpoint, unit)} ${unit}. ${reading.gloss}.`}</span>
                  </dd>
                </div>
              )
            })}
          </dl>
        </section>

        <div className="dx-aside">
          <section className="dx-panel" aria-labelledby="dx-needs">
            <h3 id="dx-needs" className="dx-h3">Needs the operator</h3>
            {needs.length === 0 ? (
              <p className="dx-quiet">No alarms, and no maintenance proposed by the AI.</p>
            ) : (
              <ul className="dx-rows">
                {needs.map((need) => (
                  <li key={need.key} className="dx-need">
                    <span className={`dx-tag dx-tag--${need.tone}`}>{need.tag}</span>
                    <strong className="dx-need-title">{need.title}</strong>
                    <span className="dx-small dx-ink2">{need.text}</span>
                    <a className="dx-link" href={need.href}>{need.link}</a>
                  </li>
                ))}
              </ul>
            )}
          </section>

          <section className="dx-panel" aria-labelledby="dx-machines">
            <div className="dx-panel-head">
              <h3 id="dx-machines" className="dx-h3">Machines</h3>
              <a className="dx-link" href={hrefOf('health')}>Machine health</a>
            </div>
            <p className="dx-small dx-ink3 dx-sub">AI estimate of the time left before each one needs service</p>
            {health === null ? (
              <p className="dx-quiet">Waiting for the AI's estimate.</p>
            ) : (
              <ul className="dx-rows">
                {health.machines.map((machine) => {
                  const machineTone = toneOf(machine, open)
                  return (
                    <li key={machine.id} className="dx-machine">
                      <span>
                        <span className="dx-machine-name">{machine.title}</span>
                        <span className="dx-small dx-ink3">{machine.part}</span>
                      </span>
                      <span className={`dx-machine-left${machineTone ? ` dx-tag dx-tag--${machineTone}` : ''}`}>{remaining(machine)}</span>
                    </li>
                  )
                })}
              </ul>
            )}
            <p className="dx-foot">The AI was trained and tested on simulated failures only, so it says nothing about a real plant.</p>
          </section>
        </div>
      </div>
    </>
  )
}
