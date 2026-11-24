import { useState } from 'react'
import type { KeyboardEvent, PointerEvent, ReactNode } from 'react'
import { POLL_SLOW_MS, dataOf, useResource } from '../api/client'
import type { Horizon, ModelCatalog, Predictions, RuntimeLatest, Series, SeriesPoint } from '../api/types'
import { HORIZONS } from '../api/types'
import { ChartFrame, NotConnected, OriginChip, Sheet, SourceBadge } from '../design/components'
import { addMinutes, fmt, hhmm, percent, replayTime, signed } from '../app/format'
import { flagText, skillByHorizon, skillFlags } from '../app/flags'
import { lineageHref } from '../app/route'
import { FailedRoutes, QualityFlags, Section } from './shared'
import './views.css'

const WINDOWS = [60, 120, 360, 720] as const
const W = 1000
const L = 58
const R = 14
const T = 12
const B = 26

function niceScale(min: number, max: number, target = 5): { lo: number; hi: number; ticks: number[] } {
  const span = max > min ? max - min : 1
  const raw = span / target
  const mag = 10 ** Math.floor(Math.log10(raw))
  const step = ([1, 2, 5, 10].map((m) => m * mag).find((s) => s >= raw) ?? raw)
  const lo = Math.floor((max > min ? min : min - 0.5) / step) * step
  const hi = Math.ceil((max > min ? max : max + 0.5) / step) * step
  const ticks: number[] = []
  for (let v = lo; v <= hi + step / 2; v += step) ticks.push(Number(v.toFixed(10)))
  return { lo, hi, ticks }
}

/** 'M x y L x y …', with a new subpath wherever a value is missing, so a gap in the forecast is a gap in the line. */
function path(values: readonly (number | null)[], x: (i: number) => number, y: (v: number) => number): string {
  let d = ''
  let open = false
  values.forEach((v, i) => {
    if (v === null) {
      open = false
      return
    }
    d += `${open ? 'L' : 'M'}${x(i).toFixed(1)} ${y(v).toFixed(1)}`
    open = true
  })
  return d
}

type ChartProps = {
  points: readonly SeriesPoint[]
  height: number
  hover: number | null
  onHover: (index: number | null) => void
  values: (point: SeriesPoint) => (number | null)[]
  symmetric?: boolean
  unit: string
  children: (geometry: { x: (i: number) => number; y: (v: number) => number; series: (number | null)[][] }) => ReactNode
  label: string
}

/** Shared frame of both charts: axes, grid and a crosshair. The index axis is the stored two-minute step. */
function Plot({ points, height, hover, onHover, values, symmetric, unit, children, label }: ChartProps) {
  const n = points.length
  const rows = points.map(values)
  const series = Array.from({ length: rows[0]?.length ?? 0 }, (_, k) => rows.map((row) => row[k]))
  const flat = series.flat().filter((v): v is number => v !== null)
  const lowest = flat.length > 0 ? Math.min(...flat) : 0
  const highest = flat.length > 0 ? Math.max(...flat) : 0
  const extent = Math.max(Math.abs(lowest), Math.abs(highest))
  const pad = (highest - lowest) * 0.05
  const scale = symmetric ? niceScale(-extent, extent) : niceScale(lowest - pad, highest + pad)
  const plotW = W - L - R
  const plotH = height - T - B
  const x = (i: number) => L + (n <= 1 ? plotW / 2 : (i / (n - 1)) * plotW)
  const y = (v: number) => T + plotH - ((v - scale.lo) / (scale.hi - scale.lo)) * plotH
  const labelAt = Array.from({ length: 6 }, (_, k) => Math.round((k / 5) * (n - 1)))

  const move = (event: PointerEvent<SVGSVGElement>) => {
    const box = event.currentTarget.getBoundingClientRect()
    const px = ((event.clientX - box.left) / box.width) * W
    onHover(Math.min(n - 1, Math.max(0, Math.round(((px - L) / plotW) * (n - 1)))))
  }

  return (
    <svg viewBox={`0 0 ${W} ${height}`} role="img" aria-label={label} onPointerMove={move} onPointerLeave={() => onHover(null)}>
      {scale.ticks.map((tick) => (
        <g key={tick}>
          <line className={tick === 0 && symmetric ? 'fc-zero' : 'fc-grid'} x1={L} x2={W - R} y1={y(tick)} y2={y(tick)} />
          <text className="fc-tick" x={L - 8} y={y(tick)} textAnchor="end" dominantBaseline="central">{tick}</text>
        </g>
      ))}
      <text className="fc-unit" x={4} y={T + 4}>{unit}</text>
      {labelAt.map((i) => (
        <text key={i} className="fc-tick" x={x(i)} y={height - 8} textAnchor={i === 0 ? 'start' : i === n - 1 ? 'end' : 'middle'}>{hhmm(points[i].timestamp)}</text>
      ))}
      {children({ x, y, series })}
      {hover !== null ? <line className="fc-cross" x1={x(hover)} x2={x(hover)} y1={T} y2={T + plotH} /> : null}
    </svg>
  )
}

function Swatch({ kind }: { kind: 'measured' | 'forecast' | 'residual' }) {
  return (
    <svg width="28" height="8" aria-hidden="true">
      <line className={`fc-line fc-line--${kind}`} x1="0" x2="28" y1="4" y2="4" />
    </svg>
  )
}

export function Forecast() {
  const [last, setLast] = useState<(typeof WINDOWS)[number]>(120)
  const [horizon, setHorizon] = useState<Horizon>(10)
  const [hover, setHover] = useState<number | null>(null)
  const series = useResource<Series>(`/runtime/series?tag=power&last=${last}`)
  const forecasts = useResource<Predictions>('/predictions/latest')
  const latest = useResource<RuntimeLatest>('/runtime/latest')
  const models = useResource<ModelCatalog>('/models', POLL_SLOW_MS)

  const seriesData = dataOf(series)
  const forecastData = dataOf(forecasts)
  const points = seriesData?.points ?? []
  const n = points.length
  const cursor = hover === null ? n - 1 : Math.min(hover, n - 1)
  const point = n > 0 ? points[cursor] : null
  const forecastKey = `forecast_${horizon}min` as const
  const residualKey = `residual_${horizon}min` as const
  const hasResidual = points.some((p) => p[residualKey] !== null)
  const quality = forecastData?.contract.quality ?? []
  const skillFlag = skillFlags(quality)
  const skill = skillByHorizon(forecastData?.contract.lineage ?? {})
  const runId = forecastData?.contract.run_id ?? seriesData?.contract.run_id ?? null
  const family = dataOf(models)?.forecasting?.model_family

  const onKey = (event: KeyboardEvent<HTMLDivElement>) => {
    const step = event.shiftKey ? 10 : 1
    const move = (to: number) => {
      event.preventDefault()
      setHover(Math.min(n - 1, Math.max(0, to)))
    }
    if (event.key === 'ArrowLeft') move(cursor - step)
    else if (event.key === 'ArrowRight') move(cursor + step)
    else if (event.key === 'Home') move(0)
    else if (event.key === 'End') move(n - 1)
    else if (event.key === 'Escape') setHover(null)
  }

  return (
    <div className="fc">
      <FailedRoutes routes={[['/runtime/series', series], ['/predictions/latest', forecasts], ['/runtime/latest', latest], ['/models', models]]} />
      <Sheet title="Load forecast" meta={<SourceBadge source="layer2" />}>
        <dl className="vw-strip">
          <div><dt className="t-chip">Model</dt><dd className="t-body-md">{family ?? <NotConnected compact reason="model list not received" />}</dd></div>
          <div><dt className="t-chip">Horizons</dt><dd className="t-body-md">{HORIZONS.join(', ')} minutes</dd></div>
          <div><dt className="t-chip">Last stored point</dt><dd className="t-value-md">{replayTime(seriesData?.window.last_timestamp) ?? <NotConnected compact reason="no point stored" />}</dd></div>
          <div><dt className="t-chip">Evaluation run</dt><dd>{runId ? <a className="vw-link t-value-sm" href={lineageHref(runId)}>{runId}</a> : <NotConnected compact reason="no run id received" />}</dd></div>
        </dl>

        <div className="vw-controls">
          <div className="ds-toggle" role="group" aria-label="Window">
            {WINDOWS.map((value) => (
              <button key={value} type="button" aria-pressed={last === value} className={last === value ? 'is-on' : ''} onClick={() => { setLast(value); setHover(null) }}>{value} points</button>
            ))}
          </div>
          <div className="ds-toggle" role="group" aria-label="Forecast horizon">
            {HORIZONS.map((value) => (
              <button key={value} type="button" aria-pressed={horizon === value} className={horizon === value ? 'is-on' : ''} onClick={() => setHorizon(value)}>{value} min</button>
            ))}
          </div>
          <span className="t-caption">One point is a stored two-minute step. The route returns at most 720.</span>
        </div>

        <div className="fc-readout" role="status" aria-live="polite">
          {point ? (
            <>
              <span className="t-value-md">{replayTime(point.timestamp)}</span>
              <span className="t-body-sm">Measured <strong className="t-value-md">{fmt(point.measured)}</strong> MW <OriginChip origin="MEASURED" /></span>
              <span className="t-body-sm">Forecast made {horizon} min earlier {point[forecastKey] === null ? <NotConnected compact reason="none stored for this moment" /> : <><strong className="t-value-md">{fmt(point[forecastKey])}</strong> MW <OriginChip origin="DERIVED" href={lineageHref(runId)} /></>}</span>
              <span className="t-body-sm">Residual {point[residualKey] === null ? <NotConnected compact /> : <><strong className="t-value-md">{signed(point[residualKey])}</strong> MW <OriginChip origin="DERIVED" href={lineageHref(runId)} /></>}</span>
            </>
          ) : (
            <span className="t-body-sm">{series.status === 'ok' ? 'No point stored yet.' : 'No series received.'}</span>
          )}
        </div>

        <div className="fc-charts" role="group" tabIndex={0} onKeyDown={onKey} aria-label="Charts. Left and right arrow keys move along the time axis, Shift moves ten steps, Escape clears.">
          <ChartFrame
            title="Generator power: measured and the forecast made for the same moment"
            unit="MW"
            connected={n > 0}
            reason={series.status === 'ok' ? 'no measured point stored yet' : series.status === 'error' ? `series: ${series.message}` : 'series is loading'}
            legend={
              <>
                <span><Swatch kind="measured" /> Measured <OriginChip origin="MEASURED" /></span>
                <span><Swatch kind="forecast" /> Forecast made {horizon} min earlier <OriginChip origin="DERIVED" href={lineageHref(runId)} /></span>
              </>
            }
          >
            {n > 0 ? (
              <Plot points={points} height={300} hover={hover} onHover={setHover} unit="MW" label="Measured generator power and the forecast for the same moments" values={(p) => [p.measured, p[forecastKey]]}>
                {({ x, y, series: columns }) => (
                  <>
                    <path className="fc-line fc-line--forecast" d={path(columns[1], x, y)} />
                    <path className="fc-line fc-line--measured" d={path(columns[0], x, y)} />
                  </>
                )}
              </Plot>
            ) : null}
          </ChartFrame>

          <ChartFrame
            title="Residual: measured minus the forecast made for the same moment"
            unit="MW"
            connected={n > 0 && hasResidual}
            reason={n > 0 ? `no forecast stored for these moments at ${horizon} min` : 'no measured point stored yet'}
            legend={<span><Swatch kind="residual" /> Residual, {horizon} min <OriginChip origin="DERIVED" href={lineageHref(runId)} /> · zero line drawn</span>}
          >
            {n > 0 && hasResidual ? (
              <Plot points={points} height={200} hover={hover} onHover={setHover} unit="MW" symmetric label="Residual of the forecast at the chosen horizon" values={(p) => [p[residualKey]]}>
                {({ x, y, series: columns }) => <path className="fc-line fc-line--residual" d={path(columns[0], x, y)} />}
              </Plot>
            ) : null}
          </ChartFrame>
        </div>
      </Sheet>

      <Section title="Latest forecast against holding the last value" aside={<OriginChip origin="DERIVED" href={lineageHref(runId)} />}>
        <div className="fc-cards">
          {HORIZONS.map((h) => {
            const prediction = forecastData?.predictions.find((p) => p.prediction_horizon_minutes === h)
            const issued = prediction?.timestamp
            const held = issued ? points.find((p) => p.timestamp === issued)?.measured ?? null : null
            const baseline = held ?? dataOf(latest)?.measurement?.value ?? null
            const baselineNote = held !== null ? `at the forecast's issue time ${replayTime(issued)}` : 'latest stored value (no point at the issue time in this window)'
            const flag = skillFlag.get(h)
            const value = skill.get(h)
            return (
              <article key={h} className="fc-card" aria-label={`Forecast ${h} minutes ahead`}>
                <header className="fc-card-head">
                  <h3 className="t-heading-md">{h} minutes ahead</h3>
                  {prediction ? <OriginChip origin="DERIVED" /> : null}
                </header>
                {prediction ? (
                  <>
                    <p className="fc-card-value"><span className="t-readout">{fmt(prediction.predicted_value)}</span> <span className="t-caption">MW</span></p>
                    <p className="t-caption">Issued {replayTime(issued)} for {replayTime(addMinutes(prediction.timestamp, h))}</p>
                    <dl className="fc-card-rows">
                      <div className="ds-irow"><dt className="t-body-sm">Last measured value held flat</dt><dd>{baseline === null ? <NotConnected compact /> : <><OriginChip origin="MEASURED" /> <span className="t-value-md">{fmt(baseline)} <span className="t-caption">MW</span></span></>}</dd></div>
                      <div className="ds-irow"><dt className="t-body-sm">Forecast minus held value</dt><dd>{baseline === null ? <NotConnected compact /> : <span className="t-value-md">{signed(prediction.predicted_value - baseline)} <span className="t-caption">MW</span></span>}</dd></div>
                      <div className="ds-irow"><dt className="t-body-sm">Skill against holding the last value, mean of folds</dt><dd>{value === undefined ? <NotConnected compact reason="not stated" /> : <span className="t-value-md">{percent(value)}</span>}</dd></div>
                      <div className="ds-irow"><dt className="t-body-sm">Interval</dt><dd><NotConnected compact reason="none served: the models have none" /></dd></div>
                    </dl>
                    <p className="t-caption">Held value: {baselineNote}.</p>
                  </>
                ) : (
                  <NotConnected reason={forecasts.status === 'ok' ? 'no stored forecast for this horizon' : 'forecast not received'} />
                )}
                {flag ? <p className="fc-skill t-body-sm">{flagText(`SKILL_VS_PERSISTENCE_${flag}_${h}MIN`)}</p> : null}
              </article>
            )
          })}
        </div>
        <QualityFlags quality={[...quality, ...(seriesData?.contract.quality ?? [])].filter((flag, i, all) => all.indexOf(flag) === i && !flag.startsWith('SKILL_VS'))} />
        <p className="t-body-sm vw-note">Other tags have a latest value only, no history is stored. <a className="vw-link" href="#/overview">The tag list is in Plant Overview.</a></p>
      </Section>
    </div>
  )
}
