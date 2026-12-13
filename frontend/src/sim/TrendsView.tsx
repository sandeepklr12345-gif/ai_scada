import { isStale, seriesTags } from './telemetry'
import { ChartFrame, Page } from '../design/Operator'
import { useState } from 'react'
import type { KeyboardEvent, PointerEvent } from 'react'
import { POLL_SLOW_MS, dataOf } from '../api/client'
import { linePath, niceScale } from '../views/chart'
import '../views/views.css'
import { digitsOf, simClock, simValue, useSim, useSimState } from './client'
import type { SimSeries, SimTag, SimTags } from './client'
import { Enlargeable, SimulatorGate } from './parts'

const WINDOWS = [10, 30, 60, 240, 1440] as const
/** Charts per row, and per history request: all the tags in one request would be longer than the route takes. */
const PER_ROW = 3
const POINTS = 400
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
    if (Array.isArray(value) && value.length > 0 && value.every((v) => typeof v === 'string')) return value
  } catch {
    /* the default set is used */
  }
  return DEFAULT
}

type Row = SimSeries['rows'][number]
type ChartProps = { tag: SimTag; rows: readonly Row[]; from: number; to: number; hover: number | null; onHover: (index: number | null) => void; reason: string }

function TrendFrame({ tag, rows, from, to, hover, onHover, reason, size }: ChartProps & { size: typeof SMALL }) {
  const { w: W, h: H, l: L, r: R, t: T, b: B } = size
  const values = rows.map((row) => isStale(tag.id, row) ? null : row[tag.id] ?? null)
  const name = tag.setpoint
  const setpoints = name ? rows.map((row) => row[name] ?? null) : null
  const all = [...values, ...(setpoints ?? [])].filter((v): v is number => v !== null)
  const low = all.length > 0 ? Math.min(...all) : 0
  const high = all.length > 0 ? Math.max(...all) : 1
  const pad = Math.max((high - low) * 0.06, 2 * 10 ** -digitsOf(tag.unit))
  // A value that rests at zero keeps zero as its floor: noise a little below it does not open an empty band.
  const floor = low > -0.02 * (high - low) && low - pad < 0 ? 0 : low - pad
  const scale = niceScale(floor, high + pad, size.ticks)
  const x = (clock: number) => L + ((clock - from) / (to - from)) * (W - L - R)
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
      connected={rows.length > 1}
      reason={reason}
      legend={
        <>
          <span><svg width="28" height="8" aria-hidden="true"><line className="fc-line fc-line--measured" x1="0" x2="28" y1="4" y2="4" /></svg>Value <strong className="dx-value-sm">{rows[index] && isStale(tag.id, rows[index]) ? 'Export meter stale' : simValue(values[index], tag.unit) ?? 'none'}</strong></span>
          {setpoints ? (
            <span><svg width="28" height="8" aria-hidden="true"><line className="fc-line fc-line--forecast" x1="0" x2="28" y1="4" y2="4" /></svg>Setpoint <strong className="dx-value-sm">{simValue(setpoints[index], tag.unit) ?? 'none'}</strong></span>
          ) : (
            <span className="dx-ink3">No setpoint</span>
          )}
          <span>at {simClock(rows[index]?.clock_s) ?? 'no sample'}</span>
        </>
      }
    >
      <svg viewBox={`0 0 ${W} ${H}`} role="img" aria-label={`${tag.title} against simulation time`} onPointerMove={move} onPointerLeave={() => onHover(null)}>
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
        {setpoints ? <path className="fc-line fc-line--forecast" d={linePath(setpoints, (i) => xs[i], y)} /> : null}
        <path className="fc-line fc-line--measured" d={linePath(values, (i) => xs[i], y)} />
        {hover !== null ? <line className="fc-cross" x1={xs[hover]} x2={xs[hover]} y1={T} y2={H - B} /> : null}
      </svg>
    </ChartFrame>
  )
}

/** A trend chart in the grid; once it has samples, clicking it opens it large, with the same pointer in time. */
function TrendChart(props: ChartProps) {
  if (props.rows.length < 2) return <TrendFrame {...props} size={SMALL} />
  return <Enlargeable title={props.tag.title} small={<TrendFrame {...props} size={SMALL} />} large={() => <TrendFrame {...props} size={LARGE} />} />
}

type RowProps = { tags: SimTag[]; minutes: number; from: number; to: number; hoverClock: number | null; onHoverClock: (clock: number | null) => void }

/** One row of the grid and its own history request. The pointer is kept as a time, so every row finds it in its samples. */
function TrendRow({ tags, minutes, from, to, hoverClock, onHoverClock }: RowProps) {
  const wanted = tags.flatMap((tag) => (tag.setpoint ? [tag.id, tag.setpoint] : [tag.id]))
  const series = useSim<SimSeries>(`series?tags=${seriesTags(wanted)}&minutes=${minutes}&points=${POINTS}`, POLL_TREND_MS)
  const rows = dataOf(series)?.rows ?? []
  const found = hoverClock === null ? -1 : rows.findIndex((row) => row.clock_s >= hoverClock)
  const hover = found < 0 ? null : found
  const onHover = (index: number | null) => onHoverClock(index === null ? null : (rows[index]?.clock_s ?? null))
  const reason = series.status === 'error' ? `the history route did not answer (${series.message})` : 'fewer than two samples yet: one is kept every 10 simulated seconds'
  return <>{tags.map((tag) => <TrendChart key={tag.id} tag={tag} rows={rows} from={from} to={to} hover={hover} onHover={onHover} reason={reason} />)}</>
}

export function TrendsView() {
  const state = useSimState()
  const all = dataOf(useSim<SimTags>('tags', POLL_SLOW_MS))?.tags ?? []
  const [chosen, setChosen] = useState<string[]>(savedTags)
  const [minutes, setMinutes] = useState<(typeof WINDOWS)[number]>(30)
  const [hoverClock, setHoverClock] = useState<number | null>(null)
  // in the order they were ticked: a new chart joins the end, under the ones already there
  const shown = chosen.map((id) => all.find((tag) => tag.id === id)).filter((tag): tag is SimTag => tag !== undefined)
  const groups = Array.from({ length: Math.ceil(shown.length / PER_ROW) }, (_, i) => shown.slice(i * PER_ROW, (i + 1) * PER_ROW))

  const toggle = (id: string) => {
    const next = chosen.includes(id) ? chosen.filter((other) => other !== id) : [...chosen, id]
    if (next.length === 0) return
    setChosen(next)
    try {
      window.localStorage.setItem(KEY, JSON.stringify(next))
    } catch {
      /* the choice then lasts until the page is closed */
    }
  }
  const onKey = (event: KeyboardEvent<HTMLDivElement>, now: number) => {
    // one step is one drawn sample: a kept sample every 10 s, thinned to POINTS over the window
    const step = Math.max(10, (minutes * 60) / POINTS) * (event.shiftKey ? 10 : 1)
    const from = hoverClock ?? now
    if (event.key === 'ArrowLeft') setHoverClock(Math.max(now - minutes * 60, from - step))
    else if (event.key === 'ArrowRight') setHoverClock(Math.min(now, from + step))
    else if (event.key === 'Escape') setHoverClock(null)
    else return
    event.preventDefault()
  }

  return (
    <SimulatorGate state={state}>
      {(data) => (
        <div className="sim-view">
          <Page title="Trends">
            <div className="vw-controls">
              <div className="dx-toggle" role="group" aria-label="Window in simulated time">
                {WINDOWS.map((value) => (
                  <button key={value} type="button" aria-pressed={minutes === value} className={minutes === value ? 'is-on' : ''} onClick={() => setMinutes(value)}>{value < 60 ? `${value} min` : `${value / 60} h`}</button>
                ))}
              </div>
              <span className="dx-small">Simulated time</span>
            </div>
            <fieldset className="sim-picker">
              <legend className="dx-small">Tags</legend>
              {all.map((tag) => {
                const on = chosen.includes(tag.id)
                return (
                  <label key={tag.id} className="dx-small">
                    <input type="checkbox" checked={on} disabled={on && chosen.length === 1} onChange={() => toggle(tag.id)} /> {tag.title}
                  </label>
                )
              })}
            </fieldset>
            <div className="sim-charts" role="group" tabIndex={0} onKeyDown={(event) => onKey(event, data.clock_s)} aria-label="Trend charts. Left and right arrow keys move along the time axis, Shift moves ten samples, Escape clears.">
              {groups.map((tags) => (
                <TrendRow key={tags.map((tag) => tag.id).join(',')} tags={tags} minutes={minutes} from={data.clock_s - minutes * 60} to={data.clock_s} hoverClock={hoverClock} onHoverClock={setHoverClock} />
              ))}
            </div>
          </Page>
        </div>
      )}
    </SimulatorGate>
  )
}
