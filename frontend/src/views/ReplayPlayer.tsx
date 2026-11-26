import { useEffect, useRef, useState } from 'react'
import type { KeyboardEvent, PointerEvent } from 'react'
import type { DecisionEventRow, SeriesPoint } from '../api/types'
import { fmt, replayMs, replayTime } from '../app/format'

/* The replay clock as a player. It reviews the rows already stored in the database (the last ones GET /runtime/series
   returns): play, speed, drag and step through the stored Level 2 and 3 decisions. It reads, never writes: it cannot
   move the replay feed, which runs as its own process, and the panels above keep showing the latest stored row. */

const SPEEDS = [60, 300, 1000, 3000] as const
type Speed = (typeof SPEEDS)[number]
type Mark = { index: number; level: 2 | 3; time: string }

function eventMarks(points: readonly SeriesPoint[], events: readonly DecisionEventRow[]): Mark[] {
  if (points.length === 0) return []
  const times = points.map((p) => replayMs(p.timestamp))
  const marks: Mark[] = []
  for (const row of events) {
    const level = row.decision.level
    if (level !== 'LEVEL_2' && level !== 'LEVEL_3') continue
    const t = replayMs(row.timestamp)
    if (t < times[0] || t > times[times.length - 1]) continue
    const index = times.findIndex((x) => x >= t)
    marks.push({ index, level: level === 'LEVEL_3' ? 3 : 2, time: row.timestamp })
  }
  return marks.sort((a, b) => a.index - b.index)
}

const Icon = ({ d, fill }: { d: string; fill?: boolean }) => (
  <svg className="ds-glyph" viewBox="0 0 12 12" width="12" height="12" aria-hidden="true" focusable="false">
    <path d={d} fill={fill ? 'currentColor' : 'none'} stroke="currentColor" strokeWidth="1.4" strokeLinejoin="round" />
  </svg>
)

export function ReplayPlayer({ points, events, unit, aheadMin, failed }: { points: readonly SeriesPoint[]; events: readonly DecisionEventRow[]; unit: string; aheadMin: number; failed: string | null }) {
  const n = points.length
  const last = n - 1
  const [cursor, setCursor] = useState<number | null>(null) // null: at the latest stored row
  const [playing, setPlaying] = useState(false)
  const [speed, setSpeed] = useState<Speed>(300)
  const [stopAtEvent, setStopAtEvent] = useState(true)
  const track = useRef<HTMLDivElement>(null)
  const marks = eventMarks(points, events)
  const at = cursor === null ? last : Math.min(cursor, last)
  const point = n > 0 ? points[at] : null
  const step = n > 1 ? (replayMs(points[last].timestamp) - replayMs(points[0].timestamp)) / last : 120_000
  const aheadCols = Math.round((aheadMin * 60_000) / step)
  const cols = n + aheadCols
  const frac = (i: number) => `${((i + 0.5) / cols) * 100}%`
  const values = points.map((p) => p.measured)
  const lo = Math.min(...values)
  const hi = Math.max(...values)
  const height = (v: number) => (hi > lo ? 15 + ((v - lo) / (hi - lo)) * 85 : 60)

  useEffect(() => {
    if (!playing || n === 0) return
    const from = cursor ?? last
    if (from >= last) return
    const wait = Math.max(30, (replayMs(points[from + 1].timestamp) - replayMs(points[from].timestamp)) / speed)
    const timer = window.setTimeout(() => {
      const next = from + 1
      const hit = stopAtEvent && marks.some((m) => m.index === next)
      if (next >= last) {
        setCursor(null)
        setPlaying(false)
      } else {
        setCursor(next)
        if (hit) setPlaying(false)
      }
    }, wait)
    return () => window.clearTimeout(timer)
  }, [playing, cursor, speed, stopAtEvent, n, last, points, marks])

  const seek = (i: number) => {
    const clamped = Math.max(0, Math.min(last, i))
    setCursor(clamped >= last ? null : clamped)
  }
  const fromPointer = (e: PointerEvent<HTMLDivElement>) => {
    const r = track.current?.getBoundingClientRect()
    if (!r) return
    seek(Math.floor(((e.clientX - r.left) / r.width) * cols))
  }
  const prevMark = [...marks].reverse().find((m) => m.index < at)
  const nextMark = marks.find((m) => m.index > at)
  const togglePlay = () => {
    if (playing) return setPlaying(false)
    if (cursor === null) setCursor(0)
    setPlaying(true)
  }
  const onKey = (e: KeyboardEvent<HTMLDivElement>) => {
    const keys: Record<string, () => void> = {
      ArrowLeft: () => seek(at - 1),
      ArrowRight: () => seek(at + 1),
      Home: () => seek(0),
      End: () => seek(last),
      ' ': togglePlay,
      j: () => prevMark && seek(prevMark.index),
      k: () => nextMark && seek(nextMark.index),
    }
    const run = keys[e.key]
    if (!run) return
    e.preventDefault()
    run()
  }

  if (n === 0) {
    return (
      <section className="rp" aria-label="Replay clock">
        <p className="t-body-sm rp-empty">Replay clock: no stored rows to review{failed ? ` (${failed})` : ''}.</p>
      </section>
    )
  }

  const reviewing = cursor !== null
  return (
    <section className="rp" aria-label="Replay clock">
      <div className="rp-bar">
        <button type="button" className="rp-btn rp-btn--play" onClick={togglePlay} aria-pressed={playing}>
          <Icon d={playing ? 'M3 2v8M9 2v8' : 'M3 1.5 10 6 3 10.5Z'} fill={!playing} />
          {playing ? 'Pause' : 'Play'}
        </button>
        <button type="button" className="rp-btn rp-btn--alert" disabled={marks.length === 0} onClick={() => marks[0] && seek(marks[0].index)} title={marks.length === 0 ? 'No stored Level 2 or 3 decision falls inside these rows' : undefined}>
          <Icon d="M6.8 1 2.5 7h3.2L5 11l4.5-6.2H6.3Z" fill />
          Jump to first event
        </button>
        <div className="rp-group" role="group" aria-label="Speed">
          {SPEEDS.map((s) => (
            <button key={s} type="button" className="rp-btn" aria-pressed={speed === s} onClick={() => setSpeed(s)}>{s}×</button>
          ))}
        </div>
        <div className="rp-group" role="group" aria-label="Step through events">
          <button type="button" className="rp-btn" disabled={!prevMark} onClick={() => prevMark && seek(prevMark.index)}><Icon d="M7.5 2 3.5 6l4 4" />Event</button>
          <button type="button" className="rp-btn" disabled={!nextMark} onClick={() => nextMark && seek(nextMark.index)}>Event<Icon d="M4.5 2l4 4-4 4" /></button>
        </div>
        <button type="button" className="rp-btn rp-btn--icon" disabled={!reviewing} onClick={() => { setPlaying(false); setCursor(null) }} aria-label="Back to the latest stored row" title="Back to the latest stored row">
          <Icon d="M2.5 6a3.5 3.5 0 1 0 1.2-2.6M2.5 1.5v2.4h2.4" />
        </button>
        <div className="rp-clock">
          <span className={`rp-state t-chip${reviewing ? ' is-review' : ''}`}>{reviewing ? 'Reviewing' : 'Latest row'}</span>
          <strong className="t-value-md">{replayTime(point?.timestamp)}</strong>
          <span className="t-caption">replay clock</span>
        </div>
        <label className="rp-check t-body-sm">
          <input type="checkbox" checked={stopAtEvent} onChange={(e) => setStopAtEvent(e.target.checked)} />
          Stop at the next event
        </label>
      </div>

      <div
        ref={track}
        className="rp-track"
        role="slider"
        tabIndex={0}
        aria-label="Stored rows on the replay clock"
        aria-valuemin={0}
        aria-valuemax={last}
        aria-valuenow={at}
        aria-valuetext={`${replayTime(point?.timestamp)}, ${point ? fmt(point.measured, 1) : ''} ${unit}`}
        style={{ gridTemplateColumns: `repeat(${n}, minmax(0, 1fr)) minmax(0, ${aheadCols}fr)` }}
        onPointerDown={(e) => { e.currentTarget.setPointerCapture(e.pointerId); setPlaying(false); fromPointer(e) }}
        onPointerMove={(e) => { if (e.currentTarget.hasPointerCapture(e.pointerId)) fromPointer(e) }}
        onKeyDown={onKey}
      >
        {points.map((p, i) => (
          <span key={p.measurement_id} className={`rp-row${p.quality_status === 'GOOD' ? '' : ' is-flagged'}${i > at ? ' is-after' : ''}`} style={{ height: `${height(p.measured)}%` }} />
        ))}
        <span className="rp-ahead t-caption" title={`Forecast horizon: the next ${aheadMin} min. Nothing measured exists here.`}>+{aheadMin} min</span>
        {marks.map((m) => (
          <span key={`${m.time}-${m.level}`} className={`rp-mark rp-mark--l${m.level}`} style={{ left: frac(m.index) }} title={`Level ${m.level} decision at ${replayTime(m.time)}`} />
        ))}
        <span className="rp-head" style={{ left: frac(at) }} />
      </div>

      <div className="rp-foot t-caption">
        <span><i className="rp-key rp-key--good" />stored power, GOOD quality</span>
        <span><i className="rp-key rp-key--flagged" />power with a quality flag</span>
        <span><i className="rp-key rp-key--l2" />Level 2 decision</span>
        <span><i className="rp-key rp-key--l3" />Level 3 decision</span>
        <span><i className="rp-key rp-key--ahead" />forecast horizon, nothing measured</span>
        <span className="rp-read">
          {point ? `${fmt(point.measured, 1)} ${unit}${point.forecast_2min === null ? '' : ` · 2-min forecast ${fmt(point.forecast_2min, 1)}`} · ${point.quality_status}` : ''}
        </span>
        <span className="rp-hint">Drag or use arrow keys to seek · Space plays · J / K step events · bar height is power, {fmt(lo, 0)} to {fmt(hi, 0)} {unit}</span>
        {reviewing ? <span className="rp-hint">Reviewing moves only this bar: the panels above still show the latest stored row.</span> : null}
      </div>
    </section>
  )
}
