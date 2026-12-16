import { useState } from 'react'
import type { EquipmentId } from '../components/plant/equipment'
import { savedMode, webglAvailable } from '../views/environment'
import { Plant3D } from '../views/Plant3D'
import { PlantDrawing } from '../views/PlantDrawing'
import { EQUIPMENT_ORDER } from '../views/plantData'
import { useSceneDrive } from '../sim/useSceneDrive'
import { termFor } from './glossary'
import type { MeterFrame } from './lessons'

type Props = { frame: MeterFrame; playing: boolean; second: number; manual: EquipmentId | null; onInspect: (id: EquipmentId | null) => void }

export function DemoScene({ frame, playing, second, manual, onInspect }: Props) {
  const [graphics, setGraphics] = useState(webglAvailable)
  const [view, choose] = useState(() => savedMode() ?? '3d')
  const [reason, report] = useState('')
  const mode = view === '3d' && !graphics ? 'drawing' : view
  const focus = second < 20 ? 'Generator' : second < 30 ? 'BoilerSystem' : second < 40 ? 'TurbineSystem'
    : second < 48 ? 'Generator' : 'StepUpTransformer'
  const id = manual ?? focus
  const term = termFor(id)
  const t = frame.tags
  useSceneDrive({ running: true, paused: !playing, tags: t, valves: { cooling: frame.cooling },
    transformer: { groups: frame.fans.map(running => ({ running })) } })
  const inspect = onInspect
  const tap = (value: number, unit: string, caption: string) => ({ value: value.toFixed(1), unit, caption, kind: 'simulated' as const })
  const taps = {
    steamPressure: tap(t.steam_pressure, 'MPa', 'Steam pressure'), steamTemperature: tap(t.steam_temperature, '°C', 'Steam temperature'),
    turbineSpeed: tap(t.turbine_speed, 'rpm', 'Turbine speed'), forecast: tap(frame.target, 'MW', 'Load target'),
    power: tap(frame.power, 'MW', 'Power'), feedwater: tap(t.feedwater_flow, 't/h', 'Feedwater'),
    vacuum: tap(t.condenser_pressure, 'kPa', 'Condenser'), waterTemperature: tap(t.cw_out, '°C', 'Water out'),
  }
  const readings: Partial<Record<EquipmentId, string>> = {
    BoilerSystem: 'Steam pressure ' + t.steam_pressure.toFixed(1) + ' MPa',
    TurbineSystem: 'Shaft speed ' + t.turbine_speed.toFixed(0) + ' rpm',
    Generator: 'Generation ' + frame.power + ' MW',
    StepUpTransformer: 'Winding temperature ' + t.gt_winding_c.toFixed(1) + ' °C',
    CondenserSystem: 'Condenser pressure ' + t.condenser_pressure.toFixed(1) + ' kPa',
    FeedwaterSystem: 'Feedwater flow ' + t.feedwater_flow.toFixed(1) + ' t/h',
    CoolingSystem: 'Outlet water temperature ' + t.cw_out.toFixed(1) + ' °C',
  }
  return <section className="lesson-scene" aria-label="Recorded plant">
    <div className="lesson-actions">
      <div className="dx-toggle" role="group" aria-label="Replay view">
        {(['3d', 'drawing', 'list'] as const).map(value => <button key={value} type="button" aria-pressed={mode === value}
          disabled={value === '3d' && !graphics} onClick={() => choose(value)}>{value === '3d' ? '3D' : value === 'list' ? 'List' : 'Drawing'}</button>)}
      </div>
      {manual && <button type="button" className="dx-link" onClick={() => inspect(null)}>Follow chapter</button>}
    </div>
    {!graphics && <p className="dx-small">{reason || '3D unavailable in this browser.'} Drawing and list remain available.</p>}
    {mode === '3d' ? <Plant3D caption="Recorded flow" selection={{ id }} onSelect={next => inspect(next.id)}
      onFail={message => { report(message); setGraphics(false) }} />
      : mode === 'drawing' ? <div className="replay-diagram" role="region" aria-label="Recorded plant drawing" tabIndex={0}><PlantDrawing selected={id} onSelect={inspect} taps={taps} /></div>
      : <div className="lesson-actions">{EQUIPMENT_ORDER.map(item =>
        <button type="button" className="dx-btn" aria-pressed={id === item} key={item} onClick={() => inspect(item)}>{termFor(item).title}</button>)}</div>}
    <p><strong>{term.title}</strong> {term.definition}</p>
    {readings[id] && <p className="dx-value-sm">{readings[id]}</p>}
  </section>
}
