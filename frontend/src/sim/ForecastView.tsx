import { forecastEvidence } from './forecastEvidence'
import { Info } from '../learn/Learning'
import { glossary } from '../learn/glossary'
import { ChartFrame, Missing, Page, Section } from '../design/Operator'
import { dataOf } from '../api/client'
import { linePath, niceScale } from '../views/chart'
import '../views/views.css'
import { AiLayers } from './AiLayers'
import { POLL_LOG_MS, digitsOf, simClock, simValue, useSim, useSimState } from './client'
import type { SimForecast, SimForecastTag, SimSeries } from './client'
import { Enlargeable, SimulatorGate } from './parts'

/* AI layer 1: eight process values forecast 2, 10 and 30 minutes of simulation time ahead by the research page's recipe,
   linear regression on 2-minute rows (scripts/simulator/forecast.py).
   The AI is shown only where it passed its declared test; elsewhere persistence is shown, and the row says so. Each
   forecast is scored when its time comes, so the live error sits next to the test result. */

const PAST_MIN = 30
/** The small chart in the grid, and the large one opened by clicking it: the same data, drawn with more room and detail. */
const SMALL = { w: 520, h: 150, l: 52, r: 12, t: 10, b: 22, ticks: 4 }
const LARGE = { w: 1000, h: 380, l: 64, r: 24, t: 16, b: 28, ticks: 8 }
type Size = typeof SMALL

type FanProps = { tag: SimForecastTag; rows: SimSeries['rows']; now: number; origin: number | null }

function FanPlot({ tag, rows, now, origin, size }: FanProps & { size: Size }) {
  const { w: W, h: H, l: L, r: R, t: T, b: B } = size
  const large = size === LARGE
  const values = rows.map((row) => row[tag.id] ?? null)
  const ahead = origin === null ? [] : tag.forecasts.map((f) => ({ ...f, at: origin + f.minutes * 60 }))
  const all = [...values.filter((v): v is number => v !== null), ...ahead.flatMap((f) => [f.low, f.high])]
  const low = Math.min(...all)
  const high = Math.max(...all)
  const pad = Math.max((high - low) * 0.08, 2 * 10 ** -digitsOf(tag.unit))
  const scale = niceScale(low - pad, high + pad, size.ticks)
  const from = now - PAST_MIN * 60
  const to = now + 30 * 60
  const x = (clock: number) => L + ((clock - from) / (to - from)) * (W - L - R)
  const y = (v: number) => T + (H - T - B) * (1 - (v - scale.lo) / (scale.hi - scale.lo))
  const last = tag.now
  const lastClock = origin ?? now
  const band = ahead.length > 0 && last !== null
    ? `M${x(lastClock)},${y(last)} ${ahead.map((f) => `L${x(f.at)},${y(f.high)}`).join(' ')} ${[...ahead].reverse().map((f) => `L${x(f.at)},${y(f.low)}`).join(' ')} Z`
    : null
  const path = ahead.length > 0 && last !== null ? `M${x(lastClock)},${y(last)} ${ahead.map((f) => `L${x(f.at)},${y(f.point)}`).join(' ')}` : null
  // the large chart marks every 10 minutes; the small one only its ends and now
  const minuteMarks = large ? [-20, -10, 10, 20] : []
  return (
    <svg viewBox={`0 0 ${W} ${H}`} role="img" aria-label={`${tag.title}: last ${PAST_MIN} minutes and the forecast for the next 30`}>
      {scale.ticks.map((tick) => (
        <g key={tick}>
          <line className="fc-grid" x1={L} x2={W - R} y1={y(tick)} y2={y(tick)} />
          <text className="fc-tick" x={L - 6} y={y(tick)} textAnchor="end" dominantBaseline="central">{tick}</text>
        </g>
      ))}
      {minuteMarks.map((m) => (
        <g key={m}>
          <line className="fc-grid" x1={x(now + m * 60)} x2={x(now + m * 60)} y1={T} y2={H - B} />
          <text className="fc-tick" x={x(now + m * 60)} y={H - 6} textAnchor="middle">{m > 0 ? `+${m}` : `−${-m}`} min</text>
        </g>
      ))}
      <line className="fc-zero" x1={x(now)} x2={x(now)} y1={T} y2={H - B} />
      <text className="fc-tick" x={x(now)} y={H - 6} textAnchor="middle">now</text>
      <text className="fc-tick" x={L} y={H - 6} textAnchor="start">−{PAST_MIN} min</text>
      <text className="fc-tick" x={W - R} y={H - 6} textAnchor="end">+30 min</text>
      {band ? <path className="sfc-band" d={band} /> : null}
      <path className="fc-line fc-line--measured" d={linePath(values, (i) => x(rows[i].clock_s), y)} />
      {path ? <path className="fc-line fc-line--forecast" d={path} /> : null}
      {ahead.map((f) => <circle key={f.minutes} className="sfc-dot" cx={x(f.at)} cy={y(f.point)} r={large ? 5 : 3.5} />)}
    </svg>
  )
}

/** The exact numbers behind the large chart: now, and each forecast with its 80 % interval and who made it. */
function FanNumbers({ tag }: { tag: SimForecastTag }) {
  return (
    <table className="vw-table sfc-numbers">
      <thead>
        <tr>
          <th scope="col" className="dx-h3">When</th>
          <th scope="col" className="dx-h3 vw-num">Value {tag.unit}</th>
          <th scope="col" className="dx-h3 vw-num">80 % interval</th>
          <th scope="col" className="dx-h3">By</th>
        </tr>
      </thead>
      <tbody>
        <tr>
          <th scope="row" className="dx-body">At forecast</th>
          <td className="dx-value vw-num">{simValue(tag.now, tag.unit) ?? '–'}</td>
          <td className="dx-small vw-num">2 min mean</td>
          <td className="dx-small">plant</td>
        </tr>
        {tag.forecasts.map((f) => (
          <tr key={f.minutes}>
            <th scope="row" className="dx-body">+{f.minutes} min</th>
            <td className="dx-value vw-num">{simValue(f.point, tag.unit)}</td>
            <td className="dx-value vw-num">{simValue(f.low, tag.unit)} to {simValue(f.high, tag.unit)}</td>
            <td><span className={`sfc-source dx-small${f.source === 'AI' ? '' : ' sfc-source--base'}`}>{f.source === 'AI' ? 'AI' : 'Persistence'}</span></td>
          </tr>
        ))}
      </tbody>
    </table>
  )
}

function FanLegend({ tag }: { tag: SimForecastTag }) {
  const source = tag.forecasts.length === 0 ? null : tag.forecasts.every((f) => f.source === 'AI') ? 'AI' : tag.forecasts.every((f) => f.source === 'PERSISTENCE') ? 'Persistence' : 'AI and persistence'
  return (
    <>
      <span><svg width="28" height="8" aria-hidden="true"><line className="fc-line fc-line--measured" x1="0" x2="28" y1="4" y2="4" /></svg>Last {PAST_MIN} min</span>
      <span><svg width="28" height="8" aria-hidden="true"><line className="fc-line fc-line--forecast" x1="0" x2="28" y1="4" y2="4" /></svg>{source ?? 'No forecast'} with 80 % interval</span>
    </>
  )
}

/** A chart in the grid that opens large when clicked. */
function Fan(props: FanProps) {
  const { tag, rows } = props
  const ready = rows.filter((row) => row[tag.id] != null).length + 2 * (props.origin === null ? 0 : tag.forecasts.length) >= 2
  if (!ready) return <ChartFrame title={tag.title} unit={tag.unit} connected={false} reason="fewer than two samples yet" />
  return (
    <Enlargeable
      title={tag.title}
      small={<ChartFrame title={tag.title} unit={tag.unit} connected legend={<FanLegend tag={tag} />}><FanPlot {...props} size={SMALL} /></ChartFrame>}
      large={() => (
        <ChartFrame title={tag.title} unit={tag.unit} connected legend={<FanLegend tag={tag} />}>
          <FanPlot {...props} size={LARGE} />
          <FanNumbers tag={tag} />
        </ChartFrame>
      )}
    />
  )
}

const errorText = (value: number | null, unit: string) => (value === null ? '–' : `${simValue(value, unit)}`)

function TagTable({ forecast }: { forecast: SimForecast }) {
  return (
    <div className="vw-scroll" tabIndex={0} role="region" aria-label="Forecasts by tag">
      <table className="vw-table sim-table">
        <thead>
          <tr>
            <th scope="col" className="dx-h3">Value</th>
            <th scope="col" className="dx-h3 vw-num">At forecast</th>
            {forecast.horizons_minutes.map((m) => <th key={m} scope="col" className="dx-h3 vw-num">+{m} min</th>)}
            {forecast.horizons_minutes.map(m => <th key={'score' + m} scope="col" className="dx-h3 vw-num">+{m} min MAE, AI / persistence</th>)}
          </tr>
        </thead>
        <tbody>
          {forecast.tags.map((tag) => {
            return (
              <tr key={tag.id}>
                <th scope="row" className="dx-body">{tag.title} <span className="dx-small">{tag.unit}</span></th>
                <td className="dx-value vw-num">{simValue(tag.now, tag.unit) ?? '–'}</td>
                {forecast.horizons_minutes.map((m) => {
                  const f = tag.forecasts.find((x) => x.minutes === m)
                  if (!f) return <td key={m} className="dx-small vw-num">–</td>
                  return (
                    <td key={m} className="dx-value vw-num" title={`80 % interval ${simValue(f.low, tag.unit)} to ${simValue(f.high, tag.unit)}; ${f.source === 'AI' ? 'AI, passed its test' : `persistence: the AI ${f.verdict === 'FAILED' ? 'did not pass its test' : 'has no test result'} here`}`}>
                      {simValue(f.point, tag.unit)}
                      <span className={`sfc-source dx-small${f.source === 'AI' ? '' : ' sfc-source--base'}`}>{f.source === 'AI' ? 'AI' : 'Persistence'}</span>
                    </td>
                  )
                })}
                {forecast.horizons_minutes.map(m => {
                  const live = tag.live.find(l => l.minutes === m)
                  return <td key={'score' + m} className="dx-value vw-num">{live && live.n > 0 ? <>{errorText(live.mae_ai, tag.unit)} / {errorText(live.mae_persistence, tag.unit)} <span className="dx-small">n {live.n}</span></> : <span className="dx-small">none scored yet</span>}</td>
                })}
              </tr>
            )
          })}
        </tbody>
      </table>
    </div>
  )
}

export function SimForecastView() {
  const state = useSimState()
  const resource = useSim<SimForecast>('forecast', POLL_LOG_MS)
  const forecast = forecastEvidence(dataOf(resource), dataOf(state))
  const ids = forecast?.tags.map((t) => t.id).join(',') ?? null
  const series = dataOf(useSim<SimSeries>(ids ? `series?tags=${ids}&minutes=${PAST_MIN}&points=180` : null, POLL_LOG_MS))
  return (
    <SimulatorGate state={state}>
      {(data) => (
        <div className="sim-view">
          <Page title="Forecasts" meta="Expected values and uncertainty ranges" />
          <Section title="AI layers"><AiLayers here="sim-forecast" /></Section>
          {!forecast ? (
            resource.status === 'ok' ? <Missing reason="Waiting for a forecast from this run" /> :
            resource.status === 'error' ? <Missing reason={`Forecasts: ${resource.message}`} /> : <p className="dx-small vw-loading" role="status">Loading forecasts…</p>
          ) : (
            <>
              <p className="dx-small sim-read" role="status">
                <strong className="dx-small">{forecast.status === 'ready' ? 'Forecasting' : 'Not forecasting'}</strong>{' '}
                {forecast.status === 'ready' ? `Last forecast at ${simClock(forecast.origin_clock_s)} of the simulation clock, one every ${forecast.step_minutes} simulated minutes. ${forecast.model}.` : `${forecast.status.charAt(0).toUpperCase()}${forecast.status.slice(1)}.`}
              </p>
              <p className="dx-body">Each estimate starts from a two-minute average. Persistence <Info term={glossary.find(t => t.title === 'Persistence')!} /> carries that average forward when the model has no passing test.
                Mean absolute error (MAE) <Info term={glossary.find(t => t.title === 'Mean absolute error')!} /> compares completed forecasts in the units of the reading. Lower is better. The count shows how many have been scored.</p>
              <details className="trend-choices">
                <summary>Where these forecasts come from</summary>
                <p>The simulator uses {forecast.model}. Review <a className="dx-link" href="#/sim-checks">model checks for this simulator</a>.</p>
                <p>The separate 600 MW research study found lower average error for persistence at all three horizons. See the <a className="dx-link" href="https://github.com/sandeepklr12345-gif/ai_scada/blob/main/docs/MODEL_CARD_unit1_forecast.md">research model card and chronological benchmark</a>.</p>
              </details>
              <Section title="Warnings for decision support">
                {forecast.status !== 'ready' ? <p>Forecast warnings unavailable.</p> : forecast.warnings.length === 0 ? (
                  <p className="dx-body vw-note">No forecast crosses an alarm limit. Only forecasts that passed their test can raise a warning.</p>
                ) : (
                  <ul className="sfc-warnings">
                    {forecast.warnings.map((w) => <li key={w.id} className="dx-body"><span className="dx-state dx-state--l2 dx-small">{w.severity}</span> {w.text}</li>)}
                  </ul>
                )}
              </Section>
              <Section title="Process values"><TagTable forecast={forecast} /></Section>
              <div className="sim-charts">
                {forecast.tags.map((tag) => <Fan key={tag.id} tag={tag} rows={series?.run === data.run ? series.rows.filter(row => row.clock_s <= data.clock_s) : []} now={data.clock_s} origin={forecast.origin_clock_s} />)}
              </div>
              <ul className="dx-small sfc-notes">
                {Object.values(forecast.limits).map((text) => <li key={text}>{text}</li>)}
                <li>{forecast.note}</li>
              </ul>
            </>
          )}
        </div>
      )}
    </SimulatorGate>
  )
}
