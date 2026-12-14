import { equipmentSignals, type Markers } from './equipmentSignals'
import type { AlarmJump } from './alarmModel'
import { meterIssue } from './telemetry'
import { GroupRows, Measurement, Page, Reading } from '../design/Operator'
import { useEffect, useMemo, useRef, useState } from 'react'
import type { ReactNode } from 'react'
import { POLL_SLOW_MS, dataOf } from '../api/client'
import { useSceneDrive } from './useSceneDrive'
import type { EquipmentId, EquipmentSelection } from '../components/plant/equipment'
import { saveMode, savedMode, webglAvailable } from '../views/environment'
import type { PlantMode } from '../views/environment'
import type { CameraHandle } from '../components/plant/focus'
import { PlantTools } from './PlantTools'
import { Plant3D } from '../views/Plant3D'
import { PlantDrawing } from '../views/PlantDrawing'
import type { Tap, Taps } from '../views/PlantDrawing'
import { EQUIPMENT, EQUIPMENT_ORDER } from '../views/plantData'
import { InspectorPanel } from '../views/shared'
import '../views/views.css'
import { BASIS_TEXT, POLL_LOG_MS, chanceText, simValue, useSim, useSimState } from './client'
import type { SimForecast, SimForecastTag, SimHealth, SimState, SimTag, SimTags, SimTransformer } from './client'
import { TransformerBlocks } from './cooling'
import { SimulatorGate } from './parts'

const roles: Record<EquipmentId, string> = {
  CoalHandlingSystem: 'Moves fuel from storage towards the mill.',
  CoalMill: 'Grinds the fuel before it reaches the boiler.',
  BoilerSystem: 'Heats water to make high-pressure steam.',
  Chimney: 'Carries exhaust gases away from the boiler.',
  TurbineSystem: 'Steam turns the turbine blades and spins the generator shaft.',
  Generator: 'Converts the rotation of the turbine shaft into electrical power.',
  StepUpTransformer: 'Raises voltage so electricity can travel long distances with less loss.',
  CondenserSystem: 'Cools used steam back into water.',
  FeedwaterSystem: 'Returns water to the boiler for the next cycle.',
  FeedwaterPump: 'Pushes water into the high-pressure boiler.',
  CoolingSystem: 'Removes heat from the water used to cool the condenser.',
  ProcessPipes: 'Carry water and steam between machines.',
}

const READINGS: Record<EquipmentId, { tags: readonly string[]; machine?: string }> = {
  CoalHandlingSystem: { tags: ['coal_flow'] },
  CoalMill: { tags: ['mill_vibration', 'mill_current', 'coal_flow'], machine: 'mill' },
  BoilerSystem: { tags: ['steam_pressure', 'steam_temperature', 'steam_flow', 'drum_level', 'spray_flow', 'feedwater_mismatch'], machine: 'boiler' },
  Chimney: { tags: ['oxygen'] },
  TurbineSystem: { tags: ['turbine_speed', 'turbine_vibration', 'turbine_bearing_temperature'], machine: 'turbine' },
  Generator: { tags: ['power', 'load_target', 'generator_winding_temperature'], machine: 'generator' },
  StepUpTransformer: { tags: ['gt_top_oil_c', 'gt_oil_level_pct', 'gt_tray_wet', 'gt_access_area_oil_kg', 'gt_oil_shortfall_pct', 'gt_loss_residual_mw', 'gt_loss_margin_mw', 'gt_export_age_s', 'gt_winding_c', 'gt_load_pct', 'gt_air_c', 'gt_input_mw', 'gt_export_mw', 'aux_mw', 'gt_coolers_running', 'gt_coolers_mismatch', 'gt_ageing_rate'] },
  CondenserSystem: { tags: ['condenser_pressure', 'cw_in', 'cw_out'], machine: 'condenser' },
  FeedwaterSystem: { tags: ['feedwater_flow', 'drum_level', 'feedwater_mismatch'] },
  FeedwaterPump: { tags: ['pump_vibration', 'pump_current', 'feedwater_flow'], machine: 'pump' },
  CoolingSystem: { tags: ['cw_in', 'cw_out'] },
  ProcessPipes: { tags: ['steam_pressure', 'steam_flow', 'spray_flow'] },
}
const KEY_TAGS = ['power', 'steam_pressure', 'steam_temperature', 'drum_level', 'oxygen', 'condenser_pressure', 'turbine_speed', 'feedwater_flow', 'coal_flow']

type Units = Map<string, SimTag>
type Ahead = { tags: Map<string, SimForecastTag>; ready: boolean; status: string }

/* AI layer 1 on the plant: the forecast next to each reading it covers. Where a pair failed its test the forecast is
   persistence, and the chip says so. */
const READOUT_MINUTES = 10
const sourceChip = (source: string) => <span className={`sfc-source dx-small${source === 'AI' ? '' : ' sfc-source--base'}`}>{source === 'AI' ? 'AI' : 'Persistence'}</span>

function readoutAhead(ahead: Ahead, id: string): ReactNode {
  const tag = ahead.tags.get(id)
  const f = tag?.forecasts.find((x) => x.minutes === READOUT_MINUTES)
  if (!tag || !f) return undefined
  return (
    <>
      In {READOUT_MINUTES} min <span className="dx-value-sm">{simValue(f.point, tag.unit)}</span>
      <span>({simValue(f.low, tag.unit)} to {simValue(f.high, tag.unit)})</span>
      {sourceChip(f.source)}
    </>
  )
}

const tap = (data: SimState, units: Units, id: string, caption: string): Tap => {
  const unit = units.get(id)?.unit ?? ''
  return { value: simValue(data.tags[id], unit), unit, caption, kind: 'simulated' }
}

const makeTaps = (data: SimState, units: Units): Taps => ({
  steamPressure: tap(data, units, 'steam_pressure', 'Steam pressure'),
  steamTemperature: tap(data, units, 'steam_temperature', 'Steam temperature'),
  turbineSpeed: tap(data, units, 'turbine_speed', 'Turbine speed'),
  forecast: tap(data, units, 'load_target', 'Load target'),
  power: tap(data, units, 'power', 'Power'),
  feedwater: tap(data, units, 'feedwater_flow', 'Feedwater flow'),
  vacuum: tap(data, units, 'condenser_pressure', 'Condenser pressure'),
  waterTemperature: tap(data, units, 'cw_out', 'Water out'),
})

function Inspector(props: { id: EquipmentId; data: SimState; units: Units; health: SimHealth | null; ahead: Ahead; transformer: SimTransformer | null }) {
  const { id, data, units, health, ahead, transformer } = props
  const { tags, machine: machineId } = READINGS[id]
  const forecast = tags.filter((tag) => ahead.tags.has(tag))
  const machine = data.machines.find((m) => m.id === machineId)
  const estimate = health?.machines.find((m) => m.id === machineId)?.estimate
  const why = health?.missing ?? health?.blocked ?? 'no estimate yet'
  return (
    <>
      <h2 className="dx-h3 vw-inspector-title">{EQUIPMENT[id].title}</h2>
      <p className="overview-explain">{roles[id]}</p>
      <p className="dx-sr" role="status">Showing {EQUIPMENT[id].title}</p>
      <GroupRows title="Readings">
        {tags.map((tag) => {
          const meta = units.get(tag)
          const issue = meterIssue(tag, data.tags)
          if (issue) return <Reading key={tag} label={meta?.title ?? tag} value={null} reason={issue} />
          return <Reading key={tag} label={meta?.title ?? tag} value={simValue(data.tags[tag], meta?.unit ?? '')} unit={meta?.unit} />
        })}
      </GroupRows>
      {forecast.length > 0 ? (
        <GroupRows title="Forecast" href="#/sim-forecast">
          {forecast.flatMap((tagId) => {
            const tag = ahead.tags.get(tagId)!
            if (!ahead.ready || tag.forecasts.length === 0) return [<Reading key={tagId} label={tag.title} value={null} reason={ahead.status} />]
            return [
              <div key={tagId} className="dx-reading sfc-irow-head"><dt className="dx-small">{tag.title}, {tag.unit}</dt><dd /></div>,
              ...tag.forecasts.map((f) => (
              <div key={`${tagId}-${f.minutes}`} className="dx-reading">
                <dt className="dx-small">+{f.minutes} min</dt>
                <dd>
                  <span className="dx-value">{simValue(f.point, tag.unit)}</span>
                  <span className="dx-small"> {simValue(f.low, tag.unit)} to {simValue(f.high, tag.unit)}</span> {sourceChip(f.source)}
                </dd>
              </div>
              )),
            ]
          })}
        </GroupRows>
      ) : null}
      {id === 'StepUpTransformer' ? (
        <>
          {data.grid && <a className="dx-small" href="#/grid">Follow export to the substation and feeders</a>}
          <TransformerBlocks data={transformer} />
        </>
      ) : machine ? (
        <GroupRows title="Machine">
          <Reading label="Wearing part" value={machine.part} />
          <Reading label="Service hours" value={machine.service_hours.toFixed(1)} unit="h" />
          <Reading label="Starts" value={String(machine.starts)} />
          <Reading label="State" value={machine.failed ? 'Failed' : machine.maintenance_hours_left !== null ? `In maintenance, ${machine.maintenance_hours_left} h left` : 'In service'} />
          <Reading label="Remaining service time" value={estimate ? (estimate.remaining.middle >= 8760 ? 'over 8,760' : estimate.remaining.middle.toLocaleString('en-GB')) : null} unit="h" reason={why} />
          <Reading label="Outage risk, 30 days" value={estimate ? chanceText(estimate.chance['720']) : null} reason={why} />
          {estimate ? <Reading label="Estimate by" value={BASIS_TEXT[estimate.basis]} /> : null}
        </GroupRows>
      ) : (
        <GroupRows title="Machine">
          <Reading label="Wear" value={null} reason="not one of the six machines that wear" />
        </GroupRows>
      )}
    </>
  )
}

function EquipmentList({ data, units, selected, onSelect, markers }: { markers: Markers; data: SimState; units: Units; selected: EquipmentId; onSelect: (id: EquipmentId) => void }) {
  return (
    <ul className="vw-eqlist" aria-label="Equipment">
      {EQUIPMENT_ORDER.map((id) => {
        const tag = READINGS[id].tags[0]
        const meta = units.get(tag)
        return (
          <li key={id}>
            <button type="button" className="vw-eqitem" aria-pressed={selected === id} onClick={() => onSelect(id)}>
              <span className="dx-h3">{EQUIPMENT[id].title}</span>
              {markers[id] && <span className="plant-signal dx-small" data-signal={markers[id]}>{markers[id]}</span>}
              <span className="vw-eqreading">
                <span className="dx-small">{meta?.title ?? tag}</span>
                <span className="dx-value">{simValue(data.tags[tag], meta?.unit ?? '')} <span className="dx-small">{meta?.unit}</span></span>
              </span>
            </button>
          </li>
        )
      })}
    </ul>
  )
}

export function PlantView({ overview = false, jump }: {
  overview?: boolean; jump?: Extract<AlarmJump, { view: 'plant' }>
}) {
  const [camera, setCamera] = useState<CameraHandle | null>(null)
  const [labels, setLabels] = useState(true)
  const [inspecting, setInspecting] = useState(false)
  const trigger = useRef<Element | null>(null)
  const closeButton = useRef<HTMLButtonElement>(null)
  const workspace = useRef<HTMLDivElement>(null)
  useEffect(() => {
    if (inspecting) closeButton.current?.focus()
  }, [inspecting])
  function close() {
    setInspecting(false)
    const previous = trigger.current
    if (previous?.isConnected && (previous instanceof HTMLElement || previous instanceof SVGElement)) previous.focus()
    else workspace.current?.querySelector<HTMLButtonElement>('.dx-toggle [aria-pressed=true]')?.focus()
  }
  const state = useSimState()
  const { markers, signals, notes } = useMemo(() => equipmentSignals(dataOf(state)), [state])
  const health = dataOf(useSim<SimHealth>('health', POLL_LOG_MS)) ?? null
  const tags = useSim<SimTags>('tags', POLL_SLOW_MS)
  const units: Units = useMemo(() => new Map((dataOf(tags)?.tags ?? []).map((tag) => [tag.id, tag])), [tags])
  const forecast = dataOf(useSim<SimForecast>('forecast', POLL_LOG_MS))
  const ahead: Ahead = useMemo(
    () => ({ tags: new Map((forecast?.tags ?? []).map((tag) => [tag.id, tag])), ready: forecast?.status === 'ready', status: forecast?.status ?? 'forecasts not loaded yet' }),
    [forecast],
  )
  const [selection, setSelection] = useState<EquipmentSelection>({ id: 'Generator' })
  const run = dataOf(state)?.run
  const locate = jump && jump.run === run ? jump : undefined
  const [located, setLocated] = useState<typeof locate>()
  if (locate && locate !== located) {
    setLocated(locate)
    setSelection({ id: locate.machine })
  }
  useEffect(() => {
    if (locate) workspace.current?.querySelector<HTMLElement>('.ovw-inspector-toggle')?.focus()
  }, [locate])
  const transformer = dataOf(useSim<SimTransformer>(selection.id === 'StepUpTransformer' ? 'transformer' : null, POLL_LOG_MS)) ?? null
  const webgl = webglAvailable()
  const [mode, setMode] = useState<PlantMode>(() => {
    const saved = savedMode()
    return saved === '3d' && !webgl ? 'drawing' : saved ?? (webgl ? '3d' : 'drawing')
  })
  const [sceneNote, setSceneNote] = useState<string | null>(null)
  const choose = (next: PlantMode) => {
    setSceneNote(null)
    setMode(next)
    saveMode(next)
  }
  useSceneDrive(dataOf(state))
  function inspect(next: EquipmentSelection) {
    if (overview) {
      const active = document.activeElement
      trigger.current = workspace.current?.contains(active) ? active : null
      setInspecting(true)
    }
    setSelection(next)
  }
  const select = (id: EquipmentId) => inspect({ id })

  const inspector = (data: SimState) => (
    <>
      {mode === '3d' && <button type="button" className="dx-btn" disabled={!camera}
        onClick={() => {
          camera?.focus(selection)
          workspace.current?.querySelector('.p3-stage')?.scrollIntoView?.({ block: 'nearest' })
        }}>Focus camera</button>}
      {signals.filter(signal => signal.id === selection.id).map(({ kind, text, acknowledged }, i) => (
        <p className="plant-signal" key={i} data-signal={kind}>
          <strong>{kind}</strong> · {text}
          {acknowledged !== undefined && (acknowledged ? ' · Acknowledged' : ' · Unacknowledged')}
        </p>
      ))}
      <Inspector id={selection.id} data={data} units={units} health={health} ahead={ahead} transformer={transformer} />
    </>
  )

  return (
    <SimulatorGate state={state}>
      {(data) => (
        <div className={overview ? 'ovw overview-plant' : 'ovw'} ref={workspace} data-labels={labels}
          onKeyDown={event => {
            if (overview && inspecting && event.key === 'Escape' && !event.defaultPrevented) {
              event.preventDefault()
              close()
            }
          }}>
          <div className="ovw-body">
            <div className="ovw-sheet">
              <Page
                title={overview ? 'Explore the plant' : 'Plant'}
                meta={
                  <div className="vw-meta">
                    <div className="dx-toggle" role="group" aria-label="Plant view">
                      {(['3d', 'drawing', 'list'] as const).map((value) => (
                        <button key={value} type="button" aria-pressed={mode === value} className={mode === value ? 'is-on' : ''} disabled={value === '3d' && !webgl} title={value === '3d' && !webgl ? 'This browser cannot draw 3D (no WebGL)' : undefined} onClick={() => choose(value)}>
                          {value === '3d' ? '3D' : value === 'drawing' ? 'Drawing' : 'List'}
                        </button>
                      ))}
                    </div>
                    {mode === '3d' && <>
                      <button type="button" className="dx-btn" aria-pressed={labels} onClick={() => setLabels(!labels)}>Labels</button>
                      <button type="button" className="dx-btn" disabled={!camera} onClick={() => camera?.focus(null)}>Reset camera</button>
                    </>}
                    <PlantTools overview={overview} />
                    {overview && <button type="button" className="dx-btn" onClick={() => select('StepUpTransformer')}>Inspect transformer</button>}
                  </div>
                }
              >
                {(signals.length > 0 || notes.length > 0) && (
                  <div className="plant-notices" role="group" aria-label="Equipment conditions">
                    {(Object.keys(markers) as EquipmentId[]).map(id => (
                      <button type="button" className="dx-btn" data-signal={markers[id]} key={id}
                        onClick={() => select(id)}>
                        {markers[id]} · {EQUIPMENT[id].title}
                      </button>
                    ))}
                    {notes.map(note => <span className="dx-small" key={note}>{note}</span>)}
                    <a className="dx-link dx-small" href="#/sim-alarms">Review alarms</a>
                  </div>
                )}
                {mode === 'drawing' && (!webgl || sceneNote !== null) ? (
                  <p className="dx-small vw-note" role="status">
                    {webgl ? `The 3D view stopped (${sceneNote}), so the drawing is shown. Choose 3D to try again.` : 'This browser cannot draw 3D (no WebGL), so the drawing is shown.'}
                  </p>
                ) : null}
                {mode === '3d' ? (
                  <Plant3D
                    markers={markers}
                    cameraHandle={setCamera}
                    grid={data.grid}
                    selection={selection}
                    onSelect={inspect}
                    caption="Simulated flow"
                    onFail={(message) => {
                      setSceneNote(message)
                      setMode('drawing')
                    }}
                  />
                ) : mode === 'drawing' ? (
                  <div className="vw-draw">
                    <PlantDrawing markers={markers} selected={selection.id} onSelect={select} taps={makeTaps(data, units)} />
                  </div>
                ) : (
                  <EquipmentList markers={markers} data={data} units={units} selected={selection.id} onSelect={select} />
                )}
                {!overview && <div className="vw-readouts">
                  {KEY_TAGS.map((id) => {
                    const meta = units.get(id)
                    const value = data.tags[id]
                    return (
                      <Measurement
                        key={id}
                        label={meta?.title ?? id}
                        value={simValue(value, meta?.unit ?? '')}
                        unit={meta?.unit ?? ''}
                        scale={id === 'power' ? { min: '0', max: '600', fraction: value / 600 } : undefined}
                        ahead={ahead.ready ? readoutAhead(ahead, id) : undefined}
                      />
                    )
                  })}
                </div>}
              </Page>
            </div>
            {overview ? inspecting && (
              <aside className="ovw-inspector" aria-label="Equipment inspector">
                <button className="dx-btn overview-close" type="button" aria-label="Close inspector" ref={closeButton} onClick={close}>&times;</button>
                {inspector(data)}
              </aside>
            ) : (
              <InspectorPanel reveal={selection.id} request={locate}>
                {inspector(data)}
              </InspectorPanel>
            )}
          </div>
        </div>
      )}
    </SimulatorGate>
  )
}
