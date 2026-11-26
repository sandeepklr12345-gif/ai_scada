import { useMemo, useState } from 'react'
import { POLL_SLOW_MS, dataOf, useResource } from '../api/client'
import type { DecisionHistory, LineageRunDetail, ModelCatalog, Predictions, RawSnapshot, RuntimeLatest, Series, SeriesPoint } from '../api/types'
import { HORIZONS } from '../api/types'
import type { EquipmentId, EquipmentSelection } from '../components/plant/equipment'
import { DecisionCard, DecisionRow, DecisionRowHeader, InspectorBlock, InspectorRow, NotConnected, OriginChip, Readout, Sheet, SourceBadge } from '../design/components'
import { fmt, localClock, minutesBetween, replayMs, replayTime, shortHash, signed, utcStamp } from '../app/format'
import { lineageHref } from '../app/route'
import { Plant3D } from './Plant3D'
import { PlantDrawing } from './PlantDrawing'
import { saveMode, savedMode, webglAvailable } from './environment'
import type { PlantMode } from './environment'
import type { Taps } from './PlantDrawing'
import { ReplayPlayer } from './ReplayPlayer'
import { TagBrowser } from './TagBrowser'
import { EQUIPMENT, EQUIPMENT_ORDER, KPI, SPEC, indexFeatures, read } from './plantData'
import type { FeatureIndex, Spec } from './plantData'
import { FailedRoutes, InspectorPanel, LevelCount, QualityFlags, Section, TagRow } from './shared'
import { eventKey, latestLit, toEvent, useArrival } from './decisions'
import './views.css'

const AHEAD_MIN = 30
const NO_ROW: FeatureIndex = new Map()
const PAST_ROW = 'the API serves this tag only for the latest row'

function makeTaps(index: FeatureIndex, power: number | null, forecast10: number | null): Taps {
  const tag = (spec: Spec, caption: string, digits: number) => ({ value: fmt(read(index, spec).value, digits), unit: spec.unit, caption, kind: 'measured' as const })
  return {
    steamPressure: tag(SPEC.steamPressure, 'STEAM PRESSURE', 2),
    steamTemperature: tag(SPEC.steamTemperature, 'STEAM TEMPERATURE', 1),
    turbineSpeed: { value: null, caption: 'TURBINE SPEED · no tag', kind: 'none' },
    forecast: { value: fmt(forecast10), unit: 'MW', caption: 'FORECAST +10 MIN', kind: 'derived' },
    power: { value: fmt(power), unit: 'MW', caption: 'GENERATOR POWER', kind: 'measured' },
    feedwater: tag(SPEC.feedwaterFlow, 'FEEDWATER FLOW', 1),
    vacuum: { value: null, caption: 'CONDENSER VACUUM · no tag', kind: 'none' },
    waterTemperature: { value: null, caption: 'WATER TEMP · no tag', kind: 'none' },
  }
}

type InspectorProps = {
  id: EquipmentId
  index: FeatureIndex
  rawTime: string | null
  rawContract: RawSnapshot['contract'] | undefined
  latest: RuntimeLatest | null
  forecasts: Predictions | null
  series: Series | null
  runDetail: LineageRunDetail | null
  review: SeriesPoint | null
}

function Inspector({ id, index, rawTime, rawContract, latest, forecasts, series, runDetail, review }: InspectorProps) {
  const equipment = EQUIPMENT[id]
  const generator = id === 'Generator'
  const measurement = review ? { value: review.measured, quality_status: review.quality_status, timestamp: review.timestamp } : (latest?.measurement ?? null)
  const runId = forecasts?.contract.run_id ?? null
  const lastPoint = review ?? (series && series.points.length > 0 ? series.points[series.points.length - 1] : null)
  const lineage = forecasts?.contract.lineage ?? {}
  const modelFiles = lineage.model_files_sha256 && typeof lineage.model_files_sha256 === 'object' ? Object.entries(lineage.model_files_sha256 as Record<string, string | null>) : []
  const firstModel = modelFiles.find(([name]) => name.endsWith('.joblib'))
  // A route that gave no answer (failed or still loading) must not read as an empty one: "none stored" would look like a quiet plant.
  const noLatest = latest === null ? 'latest route: no answer' : 'no replay measurement stored yet'
  const noForecast = forecasts === null ? 'predictions route: no answer' : 'no stored forecast'
  const noResidual = series === null ? 'series route: no answer' : 'no forecast stored for this moment'

  return (
    <>
      <h2 className="t-heading-lg vw-inspector-title">{equipment.title}</h2>
      <p className="ds-visually-hidden" role="status">Showing {equipment.title}</p>

      <InspectorBlock title="Measured" origin="MEASURED">
        {generator ? (
          <>
            <TagRow label="Power output" value={fmt(measurement?.value)} unit="MW" reason={noLatest} />
            <InspectorRow label="Quality status" value={measurement?.quality_status ?? null} reason={noLatest} />
            <InspectorRow label="Replay time" value={replayTime(measurement?.timestamp)} reason={noLatest} />
          </>
        ) : equipment.noTag ? (
          <InspectorRow label="Measured values" value={null} reason={equipment.noTag} />
        ) : (
          <>
            {equipment.readings.map((spec) => {
              const { value, used } = read(index, spec)
              return <TagRow key={spec.label} label={spec.label} value={fmt(value, 2)} unit={spec.unit} tags={used} reason={review ? PAST_ROW : rawContract ? 'tag not in the latest replay row' : 'raw route: no answer'} />
            })}
            <InspectorRow label="Replay time" value={review ? replayTime(review.timestamp) : rawTime} reason="no replay row received" />
          </>
        )}
      </InspectorBlock>

      <InspectorBlock title="Derived" origin="DERIVED" href={generator ? lineageHref(runId) : undefined}>
        {generator && review ? (
          <>
            {HORIZONS.map((h) => (
              <InspectorRow key={h} label={`Forecast for this moment, made ${h} min before`} value={fmt(review[`forecast_${h}min` as const])} unit="MW" reason="no forecast stored for this moment" />
            ))}
            <InspectorRow label="Interval" value={null} reason="none: the models have none" />
          </>
        ) : generator ? (
          <>
            {HORIZONS.map((h) => {
              const prediction = forecasts?.predictions.find((p) => p.prediction_horizon_minutes === h)
              return <InspectorRow key={h} label={`Forecast, ${h} min`} value={fmt(prediction?.predicted_value)} unit="MW" reason={noForecast} />
            })}
            <InspectorRow label="Interval" value={null} reason="none: the models have none" />
          </>
        ) : (
          <InspectorRow label="Derived values" value={null} reason="none for this equipment" />
        )}
      </InspectorBlock>

      {generator && forecasts ? <QualityFlags quality={forecasts.contract.quality} only={(flag) => flag.startsWith('SKILL_VS')} /> : null}

      <InspectorBlock title="Residual" origin="DERIVED" href={generator ? lineageHref(runId) : undefined}>
        {generator ? (
          <>
            {HORIZONS.map((h) => {
              const residual = lastPoint?.[`residual_${h}min` as const]
              return <InspectorRow key={h} label={`Residual, ${h} min`} value={signed(residual)} unit="MW" reason={noResidual} />
            })}
            <p className="t-caption vw-note">Measured minus the forecast issued that many minutes earlier. {lastPoint ? `At ${replayTime(lastPoint.timestamp)}.` : ''}</p>
          </>
        ) : (
          <InspectorRow label="Residual" value={null} reason="not available for this equipment" />
        )}
      </InspectorBlock>

      <InspectorBlock title="Lineage" origin="CONTEXT">
        {generator ? (
          <>
            <div className="ds-irow">
              <dt className="t-body-sm">Forecast run</dt>
              <dd>{runId ? <a className="vw-link t-value-sm" href={lineageHref(runId)}>{runId}</a> : <NotConnected compact reason="no run id received" />}</dd>
            </div>
            <InspectorRow label="Run created" value={utcStamp(typeof lineage.evaluation_created_utc === 'string' ? lineage.evaluation_created_utc : null)} reason="not stated" />
            <InspectorRow label="Model file hash" value={shortHash(firstModel?.[1])} reason="not stated" />
            <InspectorRow
              label="Register claims citing the run"
              value={runDetail?.claims_register_available ? String(runDetail.claims.length) : null}
              reason="from the Lineage route"
            />
          </>
        ) : (
          <>
            <InspectorRow label="Source" value={rawContract?.source_id ?? null} reason="no replay row received" />
            <InspectorRow label="Unit" value={rawContract?.unit_id ?? null} reason="no replay row received" />
            <InspectorRow label="Time basis" value={rawContract?.time_basis ? 'Replay clock, not a plant clock' : null} reason="no replay row received" />
          </>
        )}
      </InspectorBlock>
    </>
  )
}

function EquipmentList({ index, power, selected, onSelect }: { index: FeatureIndex; power: number | null; selected: EquipmentId | null; onSelect: (id: EquipmentId) => void }) {
  return (
    <ul className="vw-eqlist" aria-label="Equipment">
      {EQUIPMENT_ORDER.map((id) => {
        const equipment = EQUIPMENT[id]
        const spec = equipment.readings[0]
        const reading = id === 'Generator' ? { label: 'Power output', unit: 'MW', value: power } : spec ? { label: spec.label, unit: spec.unit, value: read(index, spec).value } : null
        return (
          <li key={id}>
            <button type="button" className="vw-eqitem" aria-pressed={selected === id} onClick={() => onSelect(id)}>
              <span className="t-heading-md">{equipment.title}</span>
              <span className="vw-eqreading">
                {reading === null ? <NotConnected compact reason="no measured tag" /> : (
                  <>
                    <span className="t-caption">{reading.label}</span>
                    {reading.value === null ? <NotConnected compact /> : <span className="t-value-md">{fmt(reading.value, 1)} <span className="t-caption">{reading.unit}</span></span>}
                  </>
                )}
              </span>
            </button>
          </li>
        )
      })}
    </ul>
  )
}

export function Overview() {
  const latest = useResource<RuntimeLatest>('/runtime/latest')
  const raw = useResource<RawSnapshot>('/runtime/raw')
  const forecasts = useResource<Predictions>('/predictions/latest')
  const decisions = useResource<DecisionHistory>('/decision/history')
  const series = useResource<Series>('/runtime/series?tag=power&last=120')
  const models = useResource<ModelCatalog>('/models', POLL_SLOW_MS)
  // The inspector always shows one piece of equipment; the Generator is the first. The 3D view also tells which mill or pump.
  const [selection, setSelection] = useState<EquipmentSelection>({ id: 'Generator' })
  const selected = selection.id
  const select = (id: EquipmentId) => setSelection({ id })
  const webgl = webglAvailable()
  const [mode, setMode] = useState<PlantMode>(() => {
    const saved = savedMode()
    return saved === '3d' && !webgl ? 'drawing' : saved ?? (webgl ? '3d' : 'drawing')
  })
  const [sceneNote, setSceneNote] = useState<string | null>(null)
  const [cursor, setCursor] = useState<number | null>(null)
  const choose = (next: PlantMode) => {
    setMode(next)
    saveMode(next)
  }

  const rawData = dataOf(raw)
  const latestData = dataOf(latest)
  const forecastData = dataOf(forecasts)
  const decisionData = dataOf(decisions)
  const seriesData = dataOf(series)
  const modelData = dataOf(models)
  const latestIndex = useMemo(() => indexFeatures(rawData?.available ? rawData.features : undefined), [rawData])
  // Reviewing a stored row: power, its quality, forecasts and residuals have history; the other tags are served only for
  // the latest row, so they show as not connected rather than as a value from another moment.
  const points = seriesData?.points ?? []
  const review = cursor !== null && cursor < points.length - 1 ? points[cursor] : null
  const index = review ? NO_ROW : latestIndex
  const measurement = review ? { value: review.measured, quality_status: review.quality_status, timestamp: review.timestamp } : (latestData?.measurement ?? null)
  const power = measurement?.value ?? null
  const allEvents = decisionData?.events ?? []
  const events = review ? allEvents.filter((row) => replayMs(row.timestamp) <= replayMs(review.timestamp)) : allEvents
  const clock = replayTime(measurement?.timestamp)
  const rawTime = review ? null : replayTime(rawData?.timestamp)
  // The stored measurement and the latest replay row can be one step apart. Say so where they meet, so two power numbers are not a puzzle.
  const gap = minutesBetween(clock, rawTime)
  const gapNote = gap === null || gap === 0 || clock === null || rawTime === null ? null : `${Math.abs(gap)} min ${gap > 0 ? 'later' : 'earlier'}`
  const forecast10 = review ? null : (forecastData?.predictions.find((p) => p.prediction_horizon_minutes === 10)?.predicted_value ?? null)
  const runId = forecastData?.contract.run_id ?? null
  const runDetail = useResource<LineageRunDetail>(selected === 'Generator' && runId ? `/lineage/runs/${runId}` : null, POLL_SLOW_MS)
  const lit = latestLit(events)
  const arrived = useArrival(review ? null : eventKey(lit))
  const noRow = review ? PAST_ROW : rawData === null ? 'raw route: no answer' : !rawData.available ? 'no replay row stored yet' : 'tag not in the latest replay row'

  return (
    <div className="ovw">
      <div className="ovw-body">
        <div className="ovw-sheet">
          <FailedRoutes routes={[['/runtime/latest', latest], ['/runtime/raw', raw], ['/predictions/latest', forecasts], ['/decision/history', decisions], ['/runtime/series', series]]} />
          <Sheet
            title="Plant overview"
            meta={
              <div className="vw-meta">
                <dl className="app-facts ovw-clock" aria-label="Replay clock">
                  <div><dt>Replay clock</dt><dd className="t-tag">{replayTime(latestData?.measurement?.timestamp) ?? 'Not connected'}</dd></div>
                  <div><dt>Updated</dt><dd className="t-tag">{latest.status === 'ok' ? localClock(latest.at) : 'Not connected'}</dd></div>
                </dl>
                <SourceBadge source="layer2" />
                <div className="ds-toggle" role="group" aria-label="Plant view">
                  <button type="button" aria-pressed={mode === '3d'} className={mode === '3d' ? 'is-on' : ''} disabled={!webgl} title={webgl ? undefined : 'This browser cannot draw 3D (no WebGL)'} onClick={() => { setSceneNote(null); choose('3d') }}>3D</button>
                  <button type="button" aria-pressed={mode === 'drawing'} className={mode === 'drawing' ? 'is-on' : ''} onClick={() => choose('drawing')}>Drawing</button>
                  <button type="button" aria-pressed={mode === 'list'} className={mode === 'list' ? 'is-on' : ''} onClick={() => choose('list')}>List</button>
                </div>
              </div>
            }
          >
            {review ? (
              <p className="t-body-sm ovw-review" role="status">
                <strong className="t-chip">Reviewing a stored row</strong> {clock}. Generator power, its quality, the forecasts made for this moment and the decisions up to it are of this row. The other tags are served only for the latest row.{' '}
                <button type="button" className="vw-link" onClick={() => setCursor(null)}>Back to the latest row</button>
              </p>
            ) : null}
            {!webgl || sceneNote !== null ? (
              <p className="t-caption vw-note" role="status">
                {webgl ? `The 3D view stopped (${sceneNote}), so the drawing is shown. Choose 3D to try again.` : 'This browser cannot draw 3D (no WebGL), so the drawing is shown.'}
              </p>
            ) : null}
            {/* The plant and its replay clock read as one block: on wide screens the pair fills the visible sheet in 3D. */}
            <div className={`ovw-stage${mode === '3d' ? ' ovw-stage--fill' : ''}`}>
            {mode === '3d' ? (
              <Plant3D
                selection={selection}
                onSelect={setSelection}
                onFail={(message) => {
                  setSceneNote(message)
                  setMode('drawing')
                }}
              />
            ) : mode === 'drawing' ? (
              <div className="vw-draw">
                <PlantDrawing selected={selected} onSelect={select} taps={makeTaps(index, power, forecast10)} />
              </div>
            ) : (
              <EquipmentList index={index} power={power} selected={selected} onSelect={select} />
            )}
              <ReplayPlayer points={seriesData?.points ?? []} events={events} unit={seriesData?.unit ?? 'MW'} aheadMin={AHEAD_MIN} failed={series.status === 'error' ? series.message : null} cursor={cursor} onCursor={setCursor} />
            </div>
            <div className="vw-readouts">
              <Readout label="Generator power" value={fmt(power)} unit="MW" origin="MEASURED" time={clock} reason={measurement === null ? (review ? PAST_ROW : latestData === null ? 'latest route: no answer' : 'no replay measurement stored yet') : undefined} scale={power === null ? undefined : { min: '0', max: '600', fraction: power / 600 }} />
              {KPI.map((spec) => (
                <Readout key={spec.label} label={spec.label} value={fmt(read(index, spec).value, spec === SPEC.steamPressure ? 2 : 1)} unit={spec.unit} origin="MEASURED" time={rawTime} reason={noRow} />
              ))}
            </div>
            {gapNote !== null ? (
              <p className="t-caption vw-note">
                Generator power is the stored measurement at {clock}. The other readings, and the picture's other tags, come from the latest replay row at {rawTime}, {gapNote}. That row's own power output is a different moment of the replay, so it is a different number. Both are measured replay values.
              </p>
            ) : null}
          </Sheet>

          <Section title="Recent stored decisions" aside={decisions.status === 'ok' ? <LevelCount rows={events} /> : undefined}>
            {events.length === 0 ? (
              <NotConnected reason={decisions.status === 'ok' ? 'no stored decision events' : 'decision history not received'} />
            ) : (
              <div className="vw-scroll" role="table" aria-label="Recent stored decisions" tabIndex={0}>
                <DecisionRowHeader />
                {events.slice(0, 5).map((row) => (
                  <DecisionRow key={row.event_id} event={toEvent(row)} />
                ))}
              </div>
            )}
            <p className="t-body-sm vw-note"><a className="vw-link" href="#/alarms">All stored events and what each level asks of a person</a></p>
          </Section>

          <Section title="System">
            <dl className="vw-system">
              <div className="ds-irow">
                <dt className="t-body-sm">Forecast model</dt>
                <dd>{modelData?.forecasting ? <span className="t-body-md">{modelData.forecasting.model_family} <OriginChip origin="CONTEXT" /></span> : <NotConnected compact reason="model list not received" />}</dd>
              </div>
              <div className="ds-irow">
                <dt className="t-body-sm">Forecast horizons</dt>
                <dd>{modelData?.forecasting?.horizons ? <span className="t-body-md">{modelData.forecasting.horizons.join(', ')}</span> : <NotConnected compact reason="model list not received" />}</dd>
              </div>
              <div className="ds-irow">
                <dt className="t-body-sm">Decision engine</dt>
                <dd>{modelData?.decision_support?.levels ? <span className="t-body-md">Rules · {modelData.decision_support.levels.join(', ')}</span> : <NotConnected compact reason="model list not received" />}</dd>
              </div>
              <div className="ds-irow">
                <dt className="t-body-sm">Detection</dt>
                <dd className="t-body-md">Anomaly detection: not offered (no 600 MW model)</dd>
              </div>
            </dl>
          </Section>

          <TagBrowser features={latestIndex} time={replayTime(rawData?.timestamp)} storedPower={review || power === null || clock === null || gap === null || gap === 0 ? null : { value: power, time: clock, gap: `${Math.abs(gap)} min ${gap > 0 ? 'earlier' : 'later'}` }} />
        </div>

        <InspectorPanel reveal={selected}>
          <DecisionCard event={lit} runHref={lineageHref(decisionData?.contract.run_id)} arrived={arrived} unavailable={decisions.status === 'ok' ? null : decisions.status === 'error' ? `decision history: ${decisions.message}` : 'decision history is loading'} />
          <Inspector id={selected} index={index} rawTime={rawTime} rawContract={rawData?.contract} latest={latestData} forecasts={forecastData} series={seriesData} runDetail={dataOf(runDetail)} review={review} />
        </InspectorPanel>
      </div>

    </div>
  )
}
