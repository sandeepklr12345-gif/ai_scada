import { Info, LearnButton } from '../learn/Learning'
import { glossary } from '../learn/glossary'
import { lazy, Suspense, useMemo, useState } from 'react'
import type { KeyboardEvent as ReactKeyboardEvent, PointerEvent as ReactPointerEvent } from 'react'
import { POLL_SLOW_MS, dataOf } from '../api/client'
import { hrefOf } from '../app/route'
import { POLL_LOG_MS, simClock, simValue, useSim, useSimState } from '../sim/client'
import type { SimAdvice, SimAlarm, SimHealth, SimHealthMachine, SimSeries, SimState, SimTags } from '../sim/client'
import { powerChart } from './powerChart'
import { priority } from '../sim/alarmModel'
import { meterIssue } from '../sim/telemetry'
import { overviewReadings } from './overviewReadings'
import './home.css'

const PlantView = lazy(() => import('../sim/PlantView').then(m => ({ default: m.PlantView })))

/** The four readings under the chart and the control loop that holds each one. What each means is on the Details page. */
const READINGS = [
  { tag: 'steam_pressure', loop: 'pressure', title: 'Steam pressure' },
  { tag: 'steam_temperature', loop: 'temperature', title: 'Steam temperature' },
  { tag: 'condenser_pressure', loop: 'vacuum', title: 'Condenser pressure' },
  { tag: 'oxygen', loop: 'oxygen', title: 'Oxygen in the flue gas' },
] as const
const WINDOW_MIN = 30
const POLL_SERIES_MS = 5_000
const SERIES = `series?tags=power,load_target&minutes=${WINDOW_MIN}&points=180`
const YEAR_H = 8_760

type Units = Map<string, { unit: string; title: string }>
type Tone = 'alarm' | 'warn' | 'info'
const alarmTone = { 1: 'info', 2: 'warn', 3: 'alarm' } as const

/** The page title is the unit's state, in words, with the next step when the operator has one. */
function headline(data: SimState): { title: string; lead: string; tone: Tone | null; tag: string | null; next: { href: string; text: string } | null } {
  if (!data.running) return { title: 'Simulator stopped', lead: data.fault || 'Restart the simulator to resume updates.', tone: 'alarm', tag: 'Last recorded values', next: null }
  if (data.state === 'RUNNING' && (!Number.isFinite(data.tags.power) || !Number.isFinite(data.tags.load_target))) {
    return { title: 'Generator output or target unavailable', lead: 'Waiting for current readings.', tone: null, tag: null, next: null }
  }
  const power = Number.isFinite(data.tags.power) ? Math.round(data.tags.power) : NaN
  const target = Math.round(data.tags.load_target)
  switch (data.state) {
    case 'RUNNING':
      return { title: `Generating ${power} MW`, lead: Math.abs(power - target) <= 2 ? `On target at ${target} MW.` : `Target: ${target} MW.`, tone: null, tag: null, next: null }
    case 'STARTING':
      return { title: 'The unit is starting', lead: data.stage ? `Start sequence: ${data.stage.toLowerCase()}.` : 'The start sequence is running.', tone: null, tag: null, next: null }
    case 'STOPPING':
      return { title: 'The unit is stopping', lead: Number.isFinite(power) ? `Load is coming down, now ${power} MW.` : 'Waiting for current power.', tone: null, tag: null, next: null }
    case 'TRIPPED':
      return { title: 'The unit has tripped', lead: data.first_out ? `A protection took it off the grid. First cause: ${data.first_out.text}.` : 'A protection took it off the grid.', tone: 'alarm', tag: 'Tripped', next: { href: hrefOf('controls'), text: 'Reset and restart in Controls' } }
    default:
      return { title: 'Unit state unavailable', lead: 'Waiting for a recognised state.', tone: null, tag: null, next: null }
    case 'OFFLINE':
      return { title: 'The unit is off the grid', lead: 'It is ready to start.', tone: null, tag: null, next: { href: hrefOf('controls'), text: 'Start it in Controls' } }
  }
}

function PowerChart({ series, live }: { series: SimSeries | null; live: { power: number | undefined; target: number | undefined } }) {
  const [hover, setHover] = useState<number | null>(null)
  const chart = useMemo(() => powerChart(series), [series])
  if (!chart) return <p className="dx-empty">Waiting for power history.</p>
  const { rows, ticks, x, y, t0, span, targetPath, powerPath } = chart
  const last = rows[rows.length - 1]
  const cursor = hover !== null && hover < rows.length ? hover : null
  const at = cursor === null ? null : rows[cursor]
  // At rest the readout is the live value, the same number the page title rounds.
  if (!at && (!Number.isFinite(live.power) || !Number.isFinite(live.target))) {
    return <p className="dx-empty">Waiting for current generator power and target.</p>
  }
  const power = at ? (at.power as number) : live.power
  const target = at ? at.load_target : live.target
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
    const from = cursor ?? rows.length - 1
    const moves: Record<string, number | null> = { ArrowLeft: Math.max(0, from - step), ArrowRight: from + step >= rows.length - 1 ? null : from + step, Home: 0, End: null, Escape: null }
    if (!(e.key in moves)) return
    e.preventDefault()
    setHover(moves[e.key])
  }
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
        aria-valuenow={cursor ?? rows.length - 1}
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
          <path className="dx-line-target" d={targetPath} />
          <path className="dx-line-power" d={powerPath} />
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
    .map((alarm) => ({ key: `a${alarm.id}`, tone: alarmTone[priority(alarm)], tag: alarm.acknowledged ? 'Alarm' : 'New alarm', title: alarm.text, text: meterIssue(alarm.tag, data.tags) ?? `Now ${amount(alarm.tag, alarm.value)}, limit ${amount(alarm.tag, alarm.limit)}.`, href: hrefOf('sim-alarms'), link: 'See it in Alarms' }))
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

export function HomeView() {
  const state = useSimState()
  const health = dataOf(useSim<SimHealth>('health', POLL_LOG_MS))
  const tags = dataOf(useSim<SimTags>('tags', POLL_SLOW_MS))
  const series = dataOf(useSim<SimSeries>(SERIES, POLL_SERIES_MS))
  const units: Units = useMemo(() => new Map((tags?.tags ?? []).map((tag) => [tag.id, tag])), [tags])

  return (
    <div className="dx-main overview">
      <div className="overview-title">
        <h2 className="dx-h3">Plant overview</h2>
        <div className="learn-links"><LearnButton label="Ask the plant" />
          <a className="dx-link dx-small" href={hrefOf('grid')}>Explore the grid</a>
        </div>
      </div>
      <dl className="overview-kpis" aria-label="Plant readings">
        {overviewReadings(state).map(({ label, value, hint, reason }) => (
          <div key={label}>
            <dt>{label} <Info term={glossary.find(term => term.title === label)!} /></dt>
            <dd className={value === null ? 'overview-missing' : 'overview-number'}>
              {typeof value === 'number' ? <>{simValue(value, 'MW')} <span className="dx-unit">MW</span></> : value ?? reason}
            </dd>
            {value !== null && <dd className="overview-explain">{hint}</dd>}
            {label === 'Net export' && state.status === 'ok' && reason === 'Export meter stale' &&
              state.data.tags.gt_export_age_s <= state.data.clock_s && <dd className="overview-explain">
                Last sample at {simClock(state.data.clock_s - state.data.tags.gt_export_age_s)}
              </dd>}
          </div>
        ))}
      </dl>
      {(state.status !== 'ok' || !state.data.running) && <ReplayLinks />}
      {state.status !== 'ok' ? (
        <header className="dx-head">
          <h2 className="dx-h1">{state.status === 'error' ? 'Simulator unavailable' : 'Connecting to the simulator'}</h2>
          {state.status === 'error' ? (
            <>
              <p className="dx-lead">Reconnecting automatically.</p>
              <p className="dx-meta">Start the simulator with <code className="dx-mono">python -X utf8 -m scripts.simulator.service</code> from the project root.</p>
            </>
          ) : null}
        </header>
      ) : (
        <Dashboard data={state.data} health={health} units={units} series={series} />
      )}
    </div>
  )
}

function ReplayLinks() {
  return (
    <div className="lesson-launch">
      <a className="dx-btn" href="#/demo">Demo mode</a>
      <a className="dx-link" href="#/practice">Practice scenarios</a>
      <span className="dx-small">Replays pause live monitoring in this tab.</span>
    </div>
  )
}

function Dashboard({ data, health, units, series }: { data: SimState; health: SimHealth | null; units: Units; series: SimSeries | null }) {
  const head = headline(data)
  if (!data.running) return <p role="status">{head.title}. {head.lead}</p>
  const needs = needsOf(data, health, units)
  const open = new Map((health?.advice ?? []).filter((a) => a.status === 'OPEN').map((a) => [a.machine, adviceTone(a)] as const))
  const alarmed = needs.some((need) => need.tone === 'alarm')
  const warning = needs.some((need) => need.tone === 'warn')
  const tone = head.tone ?? (alarmed ? 'alarm' : warning ? 'warn' : needs.length ? 'info' : null)
  const count = `${needs.length} open item${needs.length === 1 ? '' : 's'}`
  const tagText = head.tag ?? (needs.length === 0 ? null : count)
  return (
    <>
      <div className="overview-note">
        {needs.length > 0 && <button type="button" className="dx-btn" onClick={() => {
          document.getElementById('dx-needs')?.focus()
        }}>{count} to review</button>}
        {!health && <span>Health data unavailable</span>}
        {(health?.faults_active || data.faults.length > 0) && <span className="dx-tag dx-tag--warn">Fault injection active</span>}
      </div>
      <Suspense fallback={<p role="status">Loading plant views...</p>}>
        <PlantView overview />
      </Suspense>
      <ReplayLinks />
      <header className="dx-head">
        {tone && tagText ? <p className={`dx-tag dx-tag--${tone} dx-state-tag`}>{tagText}</p> : null}
        <h2 className="dx-h1">{head.title}</h2>
        <p className="dx-lead">
          {head.lead} {head.next ? <a className="dx-link" href={head.next.href}>{head.next.text}</a> : null}
        </p>
        <p className="dx-sr" role="status">{`${data.state}. ${count}`}</p>
      </header>

      <div className={`dx-grid${needs.length > 0 || tone ? ' dx-grid--needs' : ''}`}>
        <section className="dx-panel dx-primary" aria-labelledby="dx-power">
          <div className="dx-panel-head">
            <h2 id="dx-power" className="dx-h3">Generator power</h2>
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
                    <span className="dx-hint">{setpoint === undefined ? null : `Held at ${simValue(setpoint, unit)} ${unit}`}</span>
                  </dd>
                </div>
              )
            })}
          </dl>
        </section>

        <div className="dx-aside">
          <section className="dx-panel" aria-labelledby="dx-needs">
            <h2 id="dx-needs" tabIndex={-1} className="dx-h3">Operator attention</h2>
            {needs.length === 0 ? (
              <p className="dx-quiet">{health ? 'No active alarms or open proposals.' : 'No active alarms. Maintenance status unavailable.'}</p>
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
              <h2 id="dx-machines" className="dx-h3">Machines</h2>
              <a className="dx-link" href={hrefOf('health')}>Machine health</a>
            </div>
            <p className="dx-small dx-ink3 dx-sub">Estimated time to service</p>
            {health === null ? (
              <p className="dx-quiet">Machine estimates unavailable.</p>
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
          </section>
        </div>
      </div>
    </>
  )
}
