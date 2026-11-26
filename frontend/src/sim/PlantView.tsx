import { useEffect, useMemo, useState } from 'react'
import { POLL_SLOW_MS, dataOf } from '../api/client'
import { setPlantDrive } from '../components/plant/drive'
import type { EquipmentId, EquipmentSelection } from '../components/plant/equipment'
import { InspectorBlock, InspectorRow, OriginChip, Readout, Sheet, SourceBadge } from '../design/components'
import { saveMode, savedMode, webglAvailable } from '../views/environment'
import type { PlantMode } from '../views/environment'
import { Plant3D } from '../views/Plant3D'
import { PlantDrawing } from '../views/PlantDrawing'
import type { Tap, Taps } from '../views/PlantDrawing'
import { EQUIPMENT, EQUIPMENT_ORDER } from '../views/plantData'
import { InspectorPanel } from '../views/shared'
import '../views/views.css'
import { BASIS_TEXT, POLL_LOG_MS, chanceText, simClock, simValue, useSim, useSimState } from './client'
import type { SimHealth, SimState, SimTag, SimTags } from './client'
import { SimulatorGate, UnitStrip } from './parts'

const READINGS: Record<EquipmentId, { tags: readonly string[]; machine?: string }> = {
  CoalHandlingSystem: { tags: ['coal_flow'] },
  CoalMill: { tags: ['mill_vibration', 'mill_current', 'coal_flow'], machine: 'mill' },
  BoilerSystem: { tags: ['steam_pressure', 'steam_temperature', 'steam_flow', 'drum_level', 'spray_flow', 'feedwater_mismatch'], machine: 'boiler' },
  Chimney: { tags: ['oxygen'] },
  TurbineSystem: { tags: ['turbine_speed', 'turbine_vibration', 'turbine_bearing_temperature'], machine: 'turbine' },
  Generator: { tags: ['power', 'load_target', 'generator_winding_temperature'], machine: 'generator' },
  CondenserSystem: { tags: ['condenser_pressure', 'cw_in', 'cw_out'], machine: 'condenser' },
  FeedwaterSystem: { tags: ['feedwater_flow', 'drum_level', 'feedwater_mismatch'] },
  FeedwaterPump: { tags: ['pump_vibration', 'pump_current', 'feedwater_flow'], machine: 'pump' },
  CoolingSystem: { tags: ['cw_in', 'cw_out'] },
  ProcessPipes: { tags: ['steam_pressure', 'steam_flow', 'spray_flow'] },
}
const KEY_TAGS = ['power', 'steam_pressure', 'steam_temperature', 'drum_level', 'oxygen', 'condenser_pressure', 'turbine_speed', 'feedwater_flow', 'coal_flow']
const NOTE = 'Tuned to the real file’s coal, steam flow, pressure, O₂ and steam temperature against load. Turbine speed, condenser vacuum, cooling-water temperature and drum level have no real data to check against. Wear and its symptoms are assumptions.'

type Units = Map<string, SimTag>

const tap = (data: SimState, units: Units, id: string, caption: string): Tap => {
  const unit = units.get(id)?.unit ?? ''
  return { value: simValue(data.tags[id], unit), unit, caption, kind: 'simulated' }
}

const makeTaps = (data: SimState, units: Units): Taps => ({
  steamPressure: tap(data, units, 'steam_pressure', 'STEAM PRESSURE'),
  steamTemperature: tap(data, units, 'steam_temperature', 'STEAM TEMPERATURE'),
  turbineSpeed: tap(data, units, 'turbine_speed', 'TURBINE SPEED'),
  forecast: tap(data, units, 'load_target', 'LOAD TARGET'),
  power: tap(data, units, 'power', 'POWER'),
  feedwater: tap(data, units, 'feedwater_flow', 'FEEDWATER FLOW'),
  vacuum: tap(data, units, 'condenser_pressure', 'CONDENSER PRESSURE'),
  waterTemperature: tap(data, units, 'cw_out', 'WATER OUT'),
})

/** The scene moves with the simulated flows and speeds; it stands still when the plant does, and while time is paused. */
function useSceneDrive(data: SimState | null) {
  const t = data?.tags
  const moving = data !== null && !data.paused && data.running
  useEffect(() => {
    const share = (value: number | undefined, full: number) => (moving ? Math.max(0, (value ?? 0) / full) : 0)
    setPlantDrive({
      boilerLoad: share(t?.coal_flow, 300), steamFlow: share(t?.steam_flow, 2000), turbineSpeed: share(t?.turbine_speed, 3000) * 0.7,
      feedwaterFlow: share(t?.feedwater_flow, 2000), coalFlow: share(t?.coal_flow, 300), coolingFlow: share(data?.valves.cooling, 100),
    })
  }, [t, moving, data?.valves.cooling])
  useEffect(() => () => setPlantDrive(null), [])
}

function Inspector({ id, data, units, health }: { id: EquipmentId; data: SimState; units: Units; health: SimHealth | null }) {
  const { tags, machine: machineId } = READINGS[id]
  const machine = data.machines.find((m) => m.id === machineId)
  const estimate = health?.machines.find((m) => m.id === machineId)?.estimate
  const why = health?.missing ?? health?.blocked ?? 'no estimate yet'
  return (
    <>
      <h2 className="t-heading-lg vw-inspector-title">{EQUIPMENT[id].title}</h2>
      <p className="ds-visually-hidden" role="status">Showing {EQUIPMENT[id].title}</p>
      <InspectorBlock title="Readings" origin="SIMULATED">
        {tags.map((tag) => {
          const meta = units.get(tag)
          return <InspectorRow key={tag} label={meta?.title ?? tag} value={simValue(data.tags[tag], meta?.unit ?? '')} unit={meta?.unit} />
        })}
        <InspectorRow label="Simulation clock" value={simClock(data.clock_s)} />
      </InspectorBlock>
      {machine ? (
        <InspectorBlock title="Machine" origin="SIMULATED">
          <InspectorRow label="Wearing part" value={machine.part} />
          <InspectorRow label="Service hours" value={machine.service_hours.toFixed(1)} unit="h" />
          <InspectorRow label="Starts" value={String(machine.starts)} />
          <InspectorRow label="State" value={machine.failed ? 'FAILED' : machine.maintenance_hours_left !== null ? `IN MAINTENANCE, ${machine.maintenance_hours_left} h left` : 'IN SERVICE'} />
          <InspectorRow label="Remaining service time" value={estimate ? (estimate.remaining.middle >= 8760 ? 'over 8,760' : estimate.remaining.middle.toLocaleString('en-GB')) : null} unit="h" reason={why} />
          <InspectorRow label="Outage risk, 30 days" value={estimate ? chanceText(estimate.chance['720']) : null} reason={why} />
          {estimate ? <InspectorRow label="Estimate by" value={BASIS_TEXT[estimate.basis]} /> : null}
        </InspectorBlock>
      ) : (
        <InspectorBlock title="Machine" origin="CONTEXT">
          <InspectorRow label="Wear" value={null} reason="not one of the six machines that wear" />
        </InspectorBlock>
      )}
      <p className="t-caption vw-note">{NOTE}</p>
    </>
  )
}

function EquipmentList({ data, units, selected, onSelect }: { data: SimState; units: Units; selected: EquipmentId; onSelect: (id: EquipmentId) => void }) {
  return (
    <ul className="vw-eqlist" aria-label="Equipment">
      {EQUIPMENT_ORDER.map((id) => {
        const tag = READINGS[id].tags[0]
        const meta = units.get(tag)
        return (
          <li key={id}>
            <button type="button" className="vw-eqitem" aria-pressed={selected === id} onClick={() => onSelect(id)}>
              <span className="t-heading-md">{EQUIPMENT[id].title}</span>
              <span className="vw-eqreading">
                <span className="t-caption">{meta?.title ?? tag}</span>
                <span className="t-value-md">{simValue(data.tags[tag], meta?.unit ?? '')} <span className="t-caption">{meta?.unit}</span></span>
              </span>
            </button>
          </li>
        )
      })}
    </ul>
  )
}

export function PlantView() {
  const state = useSimState()
  const health = dataOf(useSim<SimHealth>('health', POLL_LOG_MS)) ?? null
  const tags = useSim<SimTags>('tags', POLL_SLOW_MS)
  const units: Units = useMemo(() => new Map((dataOf(tags)?.tags ?? []).map((tag) => [tag.id, tag])), [tags])
  const [selection, setSelection] = useState<EquipmentSelection>({ id: 'Generator' })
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
  const select = (id: EquipmentId) => setSelection({ id })

  return (
    <SimulatorGate state={state}>
      {(data) => (
        <div className="ovw">
          <div className="ovw-body">
            <div className="ovw-sheet">
              <Sheet
                title="Plant"
                meta={
                  <div className="vw-meta">
                    <SourceBadge source="sim" />
                    <div className="ds-toggle" role="group" aria-label="Plant view">
                      {(['3d', 'drawing', 'list'] as const).map((value) => (
                        <button key={value} type="button" aria-pressed={mode === value} className={mode === value ? 'is-on' : ''} disabled={value === '3d' && !webgl} title={value === '3d' && !webgl ? 'This browser cannot draw 3D (no WebGL)' : undefined} onClick={() => choose(value)}>
                          {value === '3d' ? '3D' : value === 'drawing' ? 'Drawing' : 'List'}
                        </button>
                      ))}
                    </div>
                  </div>
                }
              >
                <UnitStrip data={data} />
                {!webgl || sceneNote !== null ? (
                  <p className="t-caption vw-note" role="status">
                    {webgl ? `The 3D view stopped (${sceneNote}), so the drawing is shown. Choose 3D to try again.` : 'This browser cannot draw 3D (no WebGL), so the drawing is shown.'}
                  </p>
                ) : null}
                {mode === '3d' ? (
                  <Plant3D
                    selection={selection}
                    onSelect={setSelection}
                    caption="Animation follows the simulation. Nothing here was measured."
                    onFail={(message) => {
                      setSceneNote(message)
                      setMode('drawing')
                    }}
                  />
                ) : mode === 'drawing' ? (
                  <div className="vw-draw">
                    <PlantDrawing selected={selection.id} onSelect={select} taps={makeTaps(data, units)} />
                  </div>
                ) : (
                  <EquipmentList data={data} units={units} selected={selection.id} onSelect={select} />
                )}
                <div className="vw-readouts">
                  {KEY_TAGS.map((id) => {
                    const meta = units.get(id)
                    const value = data.tags[id]
                    return (
                      <Readout
                        key={id}
                        label={meta?.title ?? id}
                        value={simValue(value, meta?.unit ?? '')}
                        unit={meta?.unit ?? ''}
                        origin="SIMULATED"
                        time={simClock(data.clock_s)}
                        scale={id === 'power' ? { min: '0', max: '600', fraction: value / 600 } : undefined}
                      />
                    )
                  })}
                </div>
                <p className="t-body-sm vw-note"><OriginChip origin="SIMULATED" /> All values are live simulation. <a className="vw-link" href="#/controls">Open Controls to start, stop or change load</a></p>
              </Sheet>
            </div>
            <InspectorPanel reveal={selection.id}>
              <Inspector id={selection.id} data={data} units={units} health={health} />
            </InspectorPanel>
          </div>
        </div>
      )}
    </SimulatorGate>
  )
}
