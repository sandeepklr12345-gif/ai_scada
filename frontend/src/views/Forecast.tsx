import { useState } from 'react'
import type { KeyboardEvent, PointerEvent, ReactNode } from 'react'
import { POLL_SLOW_MS, dataOf, useResource } from '../api/client'
import type { Horizon, ModelCatalog, Predictions, RuntimeLatest, Series, SeriesPoint } from '../api/types'
import { HORIZONS } from '../api/types'
import { ChartFrame, NotConnected, OriginChip, Sheet, SourceBadge } from '../design/components'
import { addMinutes, fmt, hhmm, percent, replayTime, signed } from '../app/format'
import { flagText, skillByHorizon, skillFlags } from '../app/flags'
import { lineageHref } from '../app/route'
import { linePath, niceScale } from './chart'
import { FailedRoutes, Section } from './shared'
import './views.css'

const WINDOWS = [60, 120, 360, 720] as const
const W = 1000
const L = 58
const R = 14
const T = 12
const B = 26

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
          <div><dt className="t-chip">Last stored point</dt><dd className="t-value-md">{replayTime(seriesData?.window.last_timestamp) ?? <NotConnected compact reason="no point stored" />}</dd></div>
          <div><dt className="t-chip">Evaluation run</dt><dd>{runId ? <a className="vw-link t-value-sm" href={lineageHref(runId)}>{runId}</a> : <NotConnected compact reason="no run id received" />}</dd></div>
        </dl>

        <div className="vw-controls">
          <div className="ds-toggle" role="group" aria-label="Window">
            {WINDOWS.map((value) => (
              <button key={value} type="button" aria-pressed={last === value} className={last === value ? 'is-on' : ''} onClick={() => { setLast(value); setHover(null) }}>{value * 2 >= 60 ? `${value / 30} h` : `${value * 2} min`}</button>
            ))}
          </div>
          <div className="ds-toggle" role="group" aria-label="Forecast horizon">
            {HORIZONS.map((value) => (
              <button key={value} type="button" aria-pressed={horizon === value} className={horizon === value ? 'is-on' : ''} onClick={() => setHorizon(value)}>{value} min</button>
            ))}
          </div>
        </div>

        <div className="fc-readout" role="status" aria-live="polite">
          {point ? (
            <>
              <span className="t-value-md">{replayTime(point.timestamp)}</span>
              <span className="t-body-sm">Measured <strong className="t-value-md">{fmt(point.measured)}</strong> MW</span>
              <span className="t-body-sm">Forecast made {horizon} min earlier {point[forecastKey] === null ? <NotConnected compact reason="none stored for this moment" /> : <><strong className="t-value-md">{fmt(point[forecastKey])}</strong> MW <OriginChip origin="DERIVED" href={lineageHref(runId)} /></>}</span>
              <span className="t-body-sm">Residual {point[residualKey] === null ? <NotConnected compact /> : <><strong className="t-value-md">{signed(point[residualKey])}</strong> MW <OriginChip origin="DERIVED" href={lineageHref(runId)} /></>}</span>
            </>
          ) : (
            <span className="t-body-sm">{series.status === 'ok' ? 'No point stored yet.' : 'No series received.'}</span>
          )}
        </div>

        <div className="fc-charts" role="group" tabIndex={0} onKeyDown={onKey} aria-label="Charts. Left and right arrow keys move along the time axis, Shift moves ten steps, Escape clears.">
          <ChartFrame
            title="Generator power: measured vs forecast"
            unit="MW"
            connected={n > 0}
            reason={series.status === 'ok' ? 'no measured point stored yet' : series.status === 'error' ? `series: ${series.message}` : 'series is loading'}
            legend={
              <>
                <span><Swatch kind="measured" /> Measured</span>
                <span><Swatch kind="forecast" /> Forecast made {horizon} min earlier <OriginChip origin="DERIVED" href={lineageHref(runId)} /></span>
              </>
            }
          >
            {n > 0 ? (
              <Plot points={points} height={300} hover={hover} onHover={setHover} unit="MW" label="Measured generator power and the forecast for the same moments" values={(p) => [p.measured, p[forecastKey]]}>
                {({ x, y, series: columns }) => (
                  <>
                    <path className="fc-line fc-line--forecast" d={linePath(columns[1], x, y)} />
                    <path className="fc-line fc-line--measured" d={linePath(columns[0], x, y)} />
                  </>
                )}
              </Plot>
            ) : null}
          </ChartFrame>

          <ChartFrame
            title="Residual (measured − forecast)"
            unit="MW"
            connected={n > 0 && hasResidual}
            reason={n > 0 ? `no forecast stored for these moments at ${horizon} min` : 'no measured point stored yet'}
            legend={<span><Swatch kind="residual" /> Residual, {horizon} min <OriginChip origin="DERIVED" href={lineageHref(runId)} /></span>}
          >
            {n > 0 && hasResidual ? (
              <Plot points={points} height={200} hover={hover} onHover={setHover} unit="MW" symmetric label="Residual of the forecast at the chosen horizon" values={(p) => [p[residualKey]]}>
                {({ x, y, series: columns }) => <path className="fc-line fc-line--residual" d={linePath(columns[0], x, y)} />}
              </Plot>
            ) : null}
          </ChartFrame>
        </div>
      </Sheet>

      <Section title="Forecast vs persistence" aside={<OriginChip origin="DERIVED" href={lineageHref(runId)} />}>
        <div className="fc-cards">
          {HORIZONS.map((h) => {
            const prediction = forecastData?.predictions.find((p) => p.prediction_horizon_minutes === h)
            const issued = prediction?.timestamp
            const held = issued ? points.find((p) => p.timestamp === issued)?.measured ?? null : null
            const baseline = held ?? dataOf(latest)?.measurement?.value ?? null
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
                      <div className="ds-irow"><dt className="t-body-sm">Persistence (last value held)</dt><dd>{baseline === null ? <NotConnected compact /> : <><OriginChip origin="MEASURED" /> <span className="t-value-md">{fmt(baseline)} <span className="t-caption">MW</span></span></>}</dd></div>
                      <div className="ds-irow"><dt className="t-body-sm">Forecast − persistence</dt><dd>{baseline === null ? <NotConnected compact /> : <span className="t-value-md">{signed(prediction.predicted_value - baseline)} <span className="t-caption">MW</span></span>}</dd></div>
                      <div className="ds-irow"><dt className="t-body-sm">Skill vs persistence</dt><dd>{value === undefined ? <NotConnected compact reason="not stated" /> : <span className="t-value-md">{percent(value)}</span>}</dd></div>
                    </dl>
                  </>
                ) : (
                  <NotConnected reason={forecasts.status === 'ok' ? 'no stored forecast for this horizon' : 'forecast not received'} />
                )}
                {flag ? <p className="fc-skill t-body-sm">{flagText(`SKILL_VS_PERSISTENCE_${flag}_${h}MIN`)}</p> : null}
              </article>
            )
          })}
        </div>
      </Section>
    </div>
  )
}
