import type { EquipmentId } from '../components/plant/equipment'
import type { SimAlarm, SimState } from './client'
import { meterIssue } from './telemetry'

export type Marker = 'Trip' | 'Critical' | 'Warning' | 'Injected' | 'Failed'
export type Markers = Partial<Record<EquipmentId, Marker>>
type Signal = { id: EquipmentId; kind: Marker; text: string; acknowledged?: boolean }
const priority: Record<Marker, number> = { Trip: 5, Critical: 4, Warning: 3, Failed: 2, Injected: 1 }

// Exact simulator rule IDs and their expected tags. An alarm locates an observation,
// not its cause. A meter discrepancy, sensor drift or feedwater imbalance is ambiguous.
const alarms = new Map<string, [string, EquipmentId]>([
  ['steam_pressure_high', ['steam_pressure', 'BoilerSystem']],
  ['steam_temperature_high', ['steam_temperature', 'BoilerSystem']],
  ['steam_temperature_low', ['steam_temperature', 'BoilerSystem']],
  ['drum_level_high', ['drum_level', 'BoilerSystem']],
  ['drum_level_low', ['drum_level', 'BoilerSystem']],
  ['oxygen_low', ['oxygen', 'BoilerSystem']],
  ['condenser_pressure_high', ['condenser_pressure', 'CondenserSystem']],
  ['turbine_vibration_high', ['turbine_vibration', 'TurbineSystem']],
  ['turbine_bearing_hot', ['turbine_bearing_temperature', 'TurbineSystem']],
  ['generator_winding_hot', ['generator_winding_temperature', 'Generator']],
  ['pump_vibration_high', ['pump_vibration', 'FeedwaterPump']],
  ['mill_vibration_high', ['mill_vibration', 'CoalMill']],
  ['gt_top_oil_high', ['gt_top_oil_c', 'StepUpTransformer']],
  ['gt_winding_high', ['gt_winding_c', 'StepUpTransformer']],
  ['gt_cooler_not_running', ['gt_coolers_mismatch', 'StepUpTransformer']],
  ['gt_no_cooler', ['gt_coolers_running', 'StepUpTransformer']],
  ['gt_access_area_spill', ['gt_access_area_oil_kg', 'StepUpTransformer']],
  ['gt_oil_in_tray', ['gt_tray_wet', 'StepUpTransformer']],
  ['gt_oil_level_low', ['gt_oil_shortfall_pct', 'StepUpTransformer']],
])

const machines = new Map<string, EquipmentId>([
  ['boiler', 'BoilerSystem'], ['mill', 'CoalMill'], ['pump', 'FeedwaterPump'],
  ['condenser', 'CondenserSystem'], ['turbine', 'TurbineSystem'], ['generator', 'Generator'],
])
const trips = new Map<string, EquipmentId>([
  ['steam_overpressure', 'BoilerSystem'], ['steam_overtemperature', 'BoilerSystem'],
  ['drum_level_high', 'BoilerSystem'], ['drum_level_low', 'BoilerSystem'],
  ['overspeed', 'TurbineSystem'], ['low_vacuum', 'CondenserSystem'],
  ['high_vibration', 'TurbineSystem'], ['bearing_temperature', 'TurbineSystem'],
  ['generator_winding', 'Generator'], ['gt_top_oil', 'StepUpTransformer'],
  ['gt_winding', 'StepUpTransformer'], ['gt_cooling_lost', 'StepUpTransformer'],
])
for (const [key, id] of machines) trips.set(key + '_failed', id)

const injections = new Map<string, [EquipmentId, string]>([
  ['tube_leak', ['BoilerSystem', 'Boiler tube leak']],
  ['bearing_wear', ['TurbineSystem', 'Turbine bearing wear']],
  ['condenser_fouling', ['CondenserSystem', 'Condenser fouling']],
  ['mill_blockage', ['CoalMill', 'Coal mill blockage']],
  ['stuck_governor', ['TurbineSystem', 'Governor valve stuck']],
  ['stuck_feedwater', ['FeedwaterSystem', 'Feedwater valve stuck']],
  ['cooler_fails', ['StepUpTransformer', 'Cooler group 1 failed to run']],
  ['cooler_blocked', ['StepUpTransformer', 'Cooler group 1 partly blocked']],
  ['radiator_fouling', ['StepUpTransformer', 'Radiator fouling']],
  ['cooler_supply_lost', ['StepUpTransformer', 'Cooler supply lost']],
  ['gt_oil_leak', ['StepUpTransformer', 'Slow oil leak']],
  ['gt_winding_resistance', ['StepUpTransformer', 'Increased winding resistance']],
])

export function alarmEquipment(alarm: SimAlarm) {
  const rule = alarms.get(alarm.id)
  return rule && rule[0] === alarm.tag ? rule[1] : undefined
}

export const tripEquipment = (id: string) => trips.get(id)

export function equipmentSignals(data?: SimState | null) {
  const signals: Signal[] = []
  const markers: Markers = {}
  const notes: string[] = []
  if (!data?.running) return { markers, signals, notes }
  const faults = new Set(data.faults)
  const issue = meterIssue('gt_export_mw', data.tags)
  if (issue && ('gt_export_age_s' in data.tags || 'gt_export_mw' in data.tags)) notes.push(issue + '. Export and meter-based loss estimates are unavailable.')
  if (faults.has('gt_export_meter_bias')) notes.push('Export meter bias injected')
  if (faults.has('gt_export_meter_stale') && issue !== 'Export meter stale') notes.push('Meter failure injected')
  if (faults.has('top_oil_sensor_drift')) notes.push('Top-oil sensor drift injected')
  if (faults.has('sensor_drift')) notes.push('Steam temperature sensor drift injected')

  const first = data.first_out
  const trip = first && data.state === 'TRIPPED' && trips.get(first.id)
  if (trip && first) signals.push({ id: trip, kind: 'Trip', text: first.text })
  for (const alarm of data.alarms) {
    if (alarm.state !== 'ACTIVE') continue
    if (alarm.id === 'gt_loss_unexplained' && alarm.tag === 'gt_loss_margin_mw' && !issue) notes.push('Power difference detected. Cause unknown.')
    const id = alarmEquipment(alarm)
    if (!id) continue
    const kind = alarm.severity === 'WARNING' ? 'Warning'
      : alarm.severity === 'CRITICAL' || alarm.severity === 'HUMAN_ONLY' ? 'Critical' : null
    if (kind) signals.push({ id, kind, text: alarm.text, acknowledged: alarm.acknowledged })
  }
  for (const machine of data.machines) {
    const id = machines.get(machine.id)
    if (id && machine.failed && id !== trip) signals.push({ id, kind: 'Failed', text: machine.part })
  }
  for (const key of faults) {
    const injection = injections.get(key)
    if (injection) signals.push({ id: injection[0], kind: 'Injected', text: injection[1] })
  }

  // One outline per machine. Keep every active alarm and its own acknowledgement in the inspector.
  signals.sort((a, b) => priority[b.kind] - priority[a.kind])
  for (const signal of signals) markers[signal.id] ??= signal.kind
  return { markers, signals, notes }
}
