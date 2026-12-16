import { meterIssue, seriesTags } from './telemetry'
import { ChartFrame, Page } from '../design/Operator'
import { useState } from 'react'
import type { KeyboardEvent, PointerEvent } from 'react'
import { POLL_SLOW_MS, dataOf } from '../api/client'
import { customWindow, measured, samplePath, samples } from './history'
import { niceScale } from '../views/chart'
import '../views/views.css'
import { digitsOf, simClock, simValue, useSim, useSimState } from './client'
import type { SimEvent, SimEvents, SimSeries, SimState, SimTag, SimTags } from './client'
import { Enlargeable, SimulatorGate } from './parts'

const WINDOWS = [10, 30, 60, 240, 1440] as const
/** Charts per row, and per history request: all the tags in one request would be longer than the route takes. */
const PER_ROW = 3
const POLL_TREND_MS = 2_000
/** The chart in the grid (sized like the Forecasts charts), and the large one opened by clicking it: the same
    samples, with more room and marks. */
const SMALL = { w: 520, h: 150, l: 52, r: 12, t: 10, b: 22, ticks: 4, marks: 2 }
const LARGE = { w: 1000, h: 440, l: 64, r: 24, t: 16, b: 28, ticks: 8, marks: 8 }
const KEY = 'ai-scada-sim-trends'
const DEFAULT = ['power', 'steam_pressure', 'drum_level']

function savedTags(): string[] {
  try {
    const value: unknown = JSON.parse(window.localStorage.getItem(KEY) ?? 'null')
    if (Array.isArray(value) && value.length > 0 && value.every((v) => typeof v === 'string')) return [...new Set(value)]
  } catch {
    /* the default set is used */
  }
  return DEFAULT
}

type Row = SimSeries['rows'][number]
type ChartProps = { tag: SimTag; rows: Row[]; events: SimEvent[]; period: number; clock: number | null; from: number; to: number; hover: number | null; onHover: (index: number | null) => void; reason: string }

function TrendFrame({ tag, rows, from, to, hover, onHover, reason, period, events, clock, size }: ChartProps & { size: typeof SMALL }) {
  const { w: W, h: H, l: L, r: R, t: T, b: B } = size
  const values = rows.map((row) => measured(row, tag.id))
  const name = tag.setpoint
  const setpoints = name ? rows.map((row) => measured(row, name)) : null
  const all = [...values, ...(setpoints ?? [])].filter((v): v is number => v !== null)
  const low = all.length > 0 ? Math.min(...all) : 0
  const high = all.length > 0 ? Math.max(...all) : 1
  const pad = Math.max((high - low) * 0.06, 2 * 10 ** -digitsOf(tag.unit))
  // A value that rests at zero keeps zero as its floor: noise a little below it does not open an empty band.
  const floor = low > -0.02 * (high - low) && low - pad < 0 ? 0 : low - pad
  const scale = niceScale(floor, high + pad, size.ticks)
  const x = (clock: number) => L + ((clock - from) / Math.max(1, to - from)) * (W - L - R)
  const y = (v: number) => T + (H - T - B) * (1 - (v - scale.lo) / (scale.hi - scale.lo))
  const xs = rows.map((row) => x(row.clock_s))
  const index = hover ?? rows.length - 1
  const move = (event: PointerEvent<SVGSVGElement>) => {
    if (rows.length === 0) return
    const box = event.currentTarget.getBoundingClientRect()
    const px = ((event.clientX - box.left) / box.width) * W
    onHover(xs.reduce((best, value, i) => (Math.abs(value - px) < Math.abs(xs[best] - px) ? i : best), 0))
  }
  return (
    <ChartFrame
      title={tag.title}
      unit={tag.unit}
      connected={rows.length > 0}
      reason={reason}
      legend={
        <>
          <span><svg width="28" height="8" aria-hidden="true"><line className="fc-line fc-line--measured" x1="0" x2="28" y1="4" y2="4" /></svg>Value <strong className="dx-value-sm">{(rows[index] && meterIssue(tag.id, rows[index])) ?? simValue(values[index], tag.unit) ?? 'No sample'}</strong></span>
          {setpoints ? (
            <span><svg width="28" height="8" aria-hidden="true"><line className="fc-line fc-line--forecast" x1="0" x2="28" y1="4" y2="4" /></svg>Setpoint <strong className="dx-value-sm">{simValue(setpoints[index], tag.unit) ?? 'No sample'}</strong></span>
          ) : (
            <span className="dx-ink3">No setpoint</span>
          )}
          <span>at {simClock(clock ?? rows[index]?.clock_s) ?? 'no sample'}</span>
        </>
      }
    >
      <svg viewBox={`0 0 ${W} ${H}`} role="img" aria-label={`${tag.title} against simulation time`} onPointerMove={move} onPointerDown={move}>
        {scale.ticks.map((tick) => (
          <g key={tick}>
            <line className="fc-grid" x1={L} x2={W - R} y1={y(tick)} y2={y(tick)} />
            <text className="fc-tick" x={L - 8} y={y(tick)} textAnchor="end" dominantBaseline="central">{tick}</text>
          </g>
        ))}
        {Array.from({ length: size.marks + 1 }, (_, i) => i / size.marks).map((share) => {
          const clock = from + share * (to - from)
          return <text key={share} className="fc-tick" x={x(clock)} y={H - 7} textAnchor={share === 0 ? 'start' : share === 1 ? 'end' : 'middle'}>{clock < 0 ? '' : simClock(clock)}</text>
        })}
        {events.map(event => <line key={event.id} className="trend-event" x1={x(event.clock_s)} x2={x(event.clock_s)} y1={T} y2={H - B}>
          <title>{simClock(event.clock_s)} {event.text}</title>
        </line>)}
        {setpoints ? <path className="fc-line fc-line--forecast" d={samplePath(rows, setpoints, period, (i) => xs[i], y)} /> : null}
        <path className="fc-line fc-line--measured" d={samplePath(rows, values, period, (i) => xs[i], y)} />
        {clock !== null && clock >= from && clock <= to ? <line className="fc-cross" x1={x(clock)} x2={x(clock)} y1={T} y2={H - B} /> : null}
      </svg>
    </ChartFrame>
  )
}

/** A trend chart in the grid; once it has samples, clicking it opens it large, with the same pointer in time. */
function TrendChart(props: ChartProps) {
  if (!props.rows.length) return <TrendFrame {...props} size={SMALL} />
  return <Enlargeable title={props.tag.title} small={<TrendFrame {...props} size={SMALL} />} large={() => <TrendFrame {...props} size={LARGE} />} />
}

type WindowSpec = { minutes: number; until: number | null }
type Bounds = WindowSpec & { from: number; to: number; run: string }

function useHistory(tags: SimTag[], range: Bounds) {
  const wanted = tags.flatMap(tag => tag.setpoint ? [tag.id, tag.setpoint] : [tag.id])
  const cutoff = range.until === null ? '' : '&until_s=' + range.until
  const resource = useSim<SimSeries>(wanted.length
    ? 'series?tags=' + seriesTags(wanted) + '&minutes=' + range.minutes + '&points=1000' + cutoff
    : null, range.until === null ? POLL_TREND_MS : POLL_SLOW_MS)
  const series = dataOf(resource)
  const rows = samples(series, range.run, range.from, range.to)
  const reason = resource.status === 'error' ? 'History unavailable' : series ? 'No samples in this window for this run' : 'Loading history'
  return { rows, period: series?.sample_s ?? 0, reason }
}

function TrendRow({ tags, range, clock, select, events }: {
  tags: SimTag[]; range: Bounds; clock: number | null; select: (time: number | null) => void; events: SimEvent[]
}) {
  const { rows, period, reason } = useHistory(tags, range)
  const hover = clock === null ? null : rows.findIndex(row => row.clock_s === clock)
  const onHover = (index: number | null) => select(index === null ? null : rows[index].clock_s)
  const columns = tags.flatMap(t => [
    { id: t.id, label: t.title, unit: t.unit },
    ...(t.setpoint ? [{ id: t.setpoint, label: t.title + ' setpoint', unit: t.unit }] : []),
  ])
  const [table, setTable] = useState(false)
  const thinned = rows.some((row, i) => i && row.clock_s - rows[i - 1].clock_s > period)
  return <section aria-label={tags.map(t => t.title).join(', ')}>
    <div className="sim-charts">
      {tags.map(tag => <TrendChart key={tag.id} tag={tag} rows={rows} period={period}
        from={range.from} to={range.to} clock={clock} hover={hover} onHover={onHover} events={events} reason={reason} />)}
    </div>
    {rows.length > 0 && <>
      <div className="trend-caption dx-small">
        <button type="button" className="dx-btn" aria-expanded={table} onClick={() => setTable(!table)}>
          {table ? 'Hide table' : 'Show table'}
        </button>
        <span>{rows.length} samples from {simClock(rows[0].clock_s)} to {simClock(rows.at(-1)?.clock_s)}. Recorded every {period} s.
          {thinned && ' Some samples are missing or skipped. Narrow the window for more detail.'}</span>
      </div>
      {table && <div className="vw-scroll" tabIndex={0} role="region" aria-label="Sample history">
        <table className="vw-table sim-table">
          <thead><tr><th scope="col">Simulation time</th>
            {columns.map(c => <th scope="col" key={c.id}>{c.label} ({c.unit})</th>)}</tr></thead>
          <tbody>{rows.map(row => <tr key={row.clock_s} aria-current={clock === row.clock_s || undefined}>
            <th scope="row"><button type="button" className="dx-link" onClick={() => select(row.clock_s)}>{simClock(row.clock_s)}</button></th>
            {columns.map(c => <td className="dx-value-sm" key={c.id}>
              {meterIssue(c.id, row) ?? simValue(measured(row, c.id), c.unit) ?? 'Unavailable'}
            </td>)}
          </tr>)}</tbody>
        </table>
      </div>}
    </>}
  </section>
}

function Monitoring({ data, all, target }: { data: SimState; all: SimTag[]; target: string | null }) {
  const [chosen, setChosen] = useState<string[]>(savedTags)
  const [range, setRange] = useState<WindowSpec>({ minutes: 30, until: null })
  const [pinned, select] = useState<number | null>(null)
  const [editing, edit] = useState(false)
  const [invalid, setInvalid] = useState(false)
  const { minutes, until } = range
  const to = until ?? data.clock_s
  const from = Math.max(0, to - minutes * 60)
  const cursor = pinned !== null && pinned >= from && pinned <= to ? pinned : null
  const bounds = { ...range, from, to, run: data.run }
  const linked = all.find(tag => tag.id === target)
  const selected = chosen.map(id => all.find(tag => tag.id === id)).filter((t): t is SimTag => !!t)
  const shown = linked ? [linked, ...selected.filter(tag => tag !== linked)] : selected
  const groups = Array.from({ length: Math.ceil(shown.length / PER_ROW) }, (_, i) => shown.slice(i * PER_ROW, (i + 1) * PER_ROW))
  const { rows } = useHistory(groups[0] ?? [], bounds)
  const log = dataOf(useSim<SimEvents>('events?limit=200' + (until === null ? '' : '&until_s=' + until), POLL_TREND_MS))
  const current = log?.run === data.run ? log : null
  const events = (current?.events ?? []).filter(event => event.clock_s >= from && event.clock_s <= to &&
    ['TRIP', 'ALARM', 'SEQUENCE'].includes(event.kind)).reverse()
  const choose = (next: WindowSpec) => {
    setRange(next)
    select(null)
    edit(false)
    setInvalid(false)
  }
  const toggle = (id: string) => {
    const next = chosen.includes(id) ? chosen.filter(other => other !== id) : [...chosen, id]
    if (!next.length && linked) next.push(linked.id)
    if (!next.length) return
    setChosen(next)
    try { localStorage.setItem(KEY, JSON.stringify(next)) } catch { /* session only */ }
  }
  function move(event: KeyboardEvent<HTMLDivElement>) {
    if (event.target instanceof HTMLInputElement) return
    if (event.key === 'Escape') { select(null); return }
    if (event.key !== 'ArrowLeft' && event.key !== 'ArrowRight') return
    const direction = event.key === 'ArrowLeft' ? -1 : 1
    const at = cursor ?? rows.at(-1)?.clock_s
    if (at == null) return
    const candidates = rows.filter(row => direction * (row.clock_s - at) > 0)
    if (direction < 0) candidates.reverse()
    const next = candidates[event.shiftKey ? 9 : 0] ?? candidates.at(-1)
    if (next) select(next.clock_s)
    event.preventDefault()
  }
  return <div className="sim-view">
    <Page title="Monitoring" meta={until === null ? 'Following the simulator' : 'History only. The simulator continues running.'}>
      <div className="vw-controls">
        <div className="dx-toggle trend-range" role="group" aria-label="Window in simulated time">
          <button type="button" aria-pressed={until === null && cursor === null} onClick={() => choose({ minutes, until: null })}>Live</button>
          {WINDOWS.map(value => <button key={value} type="button" aria-pressed={minutes === value}
            onClick={() => choose({ minutes: value, until })}>{value < 60 ? value + ' min' : value / 60 + ' h'}</button>)}
          <button type="button" aria-expanded={editing} onClick={() => { edit(!editing); setInvalid(false) }}>Custom</button>
        </div>
        {until === null && <button type="button" className="dx-btn" onClick={() => choose({ minutes, until: to })}>Hold window</button>}
      </div>
      {editing && <form className="trend-caption" onSubmit={event => {
        event.preventDefault()
        const form = new FormData(event.currentTarget)
        const next = customWindow(String(form.get('from')), String(form.get('to')), data.clock_s)
        if (next) choose(next)
        else setInvalid(true)
      }}>
        <label>From minute <input name="from" className="dx-field" type="number" step="any" required defaultValue={Math.floor(from / 60)} /></label>
        <label>To minute <input name="to" className="dx-field" type="number" step="any" required defaultValue={Math.floor(to / 60)} /></label>
        <button className="dx-btn" type="submit">Apply range</button>
        <span className="dx-small">Minutes since start. Current minute {Math.floor(data.clock_s / 60)}. Up to 24 h per view.</span>
        {invalid && <span role="alert">Choose increasing times within the run, at most 1,440 minutes apart.</span>}
      </form>}
      <details className="trend-choices">
        <summary>Choose readings ({shown.length})</summary>
        <fieldset className="sim-picker">
          <legend className="dx-small">Compare on the same time axis</legend>
          {all.map(tag => {
            const on = shown.includes(tag)
            return <label key={tag.id} className="dx-small">
              <input type="checkbox" checked={on} disabled={tag === linked || (on && shown.length === 1)} onChange={() => toggle(tag.id)} /> {tag.title}
            </label>
          })}
        </fieldset>
      </details>
      {target && <p>{linked ? linked.title + ' is pinned.' : 'Requested reading unavailable.'} <a className="dx-link" href="#/trends">Return to my readings</a></p>}
      {!all.length && <p role="status">Reading list unavailable.</p>}
      <div role="group" className="trend-linked" tabIndex={0} onKeyDown={move} aria-label="Linked charts">
        <div className="trend-caption dx-small">
          <strong className="dx-value-sm">{simClock(from)} to {simClock(to)}</strong>
          <span>Arrow keys move one sample. Shift moves ten. Escape returns to latest.</span>
          {cursor !== null && <strong>Inspecting {simClock(cursor)}</strong>}
          {cursor !== null && <button type="button" className="dx-btn" onClick={() => select(null)}>Clear cursor</button>}
        </div>
        <span className="dx-sr" role="status">{cursor !== null && ('Selected time ' + simClock(cursor))}</span>
        {groups.map(tags => <TrendRow key={tags.map(tag => tag.id).join(',')} tags={tags} range={bounds}
          clock={cursor} select={select} events={events} />)}
      </div>
      <details className="trend-choices">
        <summary>Event timeline ({events.length})</summary>
        <p className="dx-small">{current ? 'Trips, alarms and sequence changes from the last 200 recorded events. Markers indicate timing only.' : 'Event history unavailable for this run.'}</p>
        <ol>{events.map(event => <li key={event.id}>
          <button type="button" className="dx-link" onClick={() => select(event.clock_s)}>{simClock(event.clock_s)}</button> {event.text}
        </li>)}</ol>
      </details>
    </Page>
  </div>
}

export function TrendsView({ target = null }: { target?: string | null }) {
  const state = useSimState()
  const all = dataOf(useSim<SimTags>('tags', POLL_SLOW_MS))?.tags ?? []
  return <SimulatorGate state={state}>
    {data => <Monitoring key={data.run} data={data} all={all} target={target} />}
  </SimulatorGate>
}
