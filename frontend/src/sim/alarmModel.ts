import type { SimAlarm, SimState } from './client'
import type { EquipmentId } from '../components/plant/equipment'
import { alarmEquipment, tripEquipment } from './equipmentSignals'

export const filters = ['All alarms', 'New', 'Acknowledged', 'Cleared'] as const
export type Filter = typeof filters[number]
export type AlarmJump = { view: 'plant'; machine: EquipmentId; run: string }
  | { view: 'sim-alarms'; occurrence: string; run: string }
type Level = 1 | 2 | 3

export function priority(alarm: SimAlarm): Level {
  if (alarm.severity === 'CRITICAL' || alarm.severity === 'HUMAN_ONLY') return 3
  return alarm.severity === 'WARNING' ? 2 : 1
}

export const priorityLabel = (alarm: SimAlarm) => priority(alarm) === 3 ? 'Critical'
  : priority(alarm) === 2 ? 'Warning' : alarm.severity === 'INFO' ? 'Information' : 'Unclassified'

export const validOccurrence = (seq?: number): seq is number => typeof seq === 'number' && Number.isSafeInteger(seq) && seq > 0

// A legacy onset can identify a chart, but never establishes an incident relationship.
export const alarmKey = (run: string, a: SimAlarm) =>
  JSON.stringify([run, 'alarm', a.id, validOccurrence(a.occurrence) ? a.occurrence : ['since', a.since_s]])

export function acknowledgement(run: string, a: SimAlarm): Record<string, string | number> {
  return validOccurrence(a.occurrence) && run ? { alarm: a.id, run, occurrence: a.occurrence } : { alarm: a.id }
}

export function acknowledgementBlock(run: string, a: SimAlarm) {
  if (a.occurrence === undefined) return null // A legacy simulator only accepts a rule ID.
  return validOccurrence(a.occurrence) && run ? null : 'Alarm identity unavailable. Refresh before acknowledging.'
}

export function tripKey(data: SimState) {
  const first = data.first_out
  return JSON.stringify([data.run, 'trip', first?.id, first?.occurrence ?? first?.clock_s])
}

export function activeNotice(data: SimState) {
  if (!data.running) return null
  const active = data.alarms.filter(a => a.state === 'ACTIVE')
  if (data.state === 'TRIPPED') {
    const first = data.first_out
    return {
      key: tripKey(data), level: 3, title: first?.text || 'Trip cause unavailable', label: 'Unit trip',
      equipment: first && tripEquipment(first.id), count: active.length, alarm: null,
      guidance: data.breaker_closed === false ? 'Generator disconnected. Review the first trip cause.' : 'Review the trip and breaker state.',
    }
  }
  const alarm = active.sort((a, b) => priority(b) - priority(a)
    || Number(a.acknowledged) - Number(b.acknowledged) || a.since_s - b.since_s)[0]
  if (!alarm) return null
  return {
    key: alarmKey(data.run, alarm), level: priority(alarm), label: priorityLabel(alarm),
    title: alarm.text, equipment: alarmEquipment(alarm), count: active.length - 1, alarm,
    guidance: alarm.id === 'gt_meter_stale' ? 'Export is unavailable. Check meter freshness.'
      : alarm.id === 'gt_loss_unexplained' ? 'Compare the two meters. The cause is unknown.'
      : alarm.id === 'gt_no_cooler' || alarm.id === 'gt_cooler_not_running'
        ? 'Cooling may be reduced. Review cooler status and winding temperature.'
        : 'Review the trend and limit.',
  }
}

function incidentKey(run: string, alarm: SimAlarm) {
  const link = alarm.incident
  if (!run || !validOccurrence(alarm.occurrence) || !link || !validOccurrence(link.occurrence) || link.occurrence >= alarm.occurrence ||
    link.subsystem !== 'transformer_cooling' || link.fault !== 'cooler_supply_lost' ||
    !['gt_no_cooler', 'gt_cooler_not_running'].includes(alarm.id) || !alarmEquipment(alarm)) return null
  return JSON.stringify([run, link.subsystem, link.fault, link.occurrence])
}

export function alarmGroups(data: SimState, filter: Filter) {
  const groups = new Map<string, SimAlarm[]>()
  for (const a of data.alarms) {
    if (filter === 'Cleared' && a.state !== 'CLEARED') continue
    if (filter === 'Acknowledged' && (a.state !== 'ACTIVE' || !a.acknowledged)) continue
    if (filter === 'New' && (a.state !== 'ACTIVE' || a.acknowledged)) continue
    const link = incidentKey(data.run, a)
    const key = link || alarmKey(data.run, a)
    const group = groups.get(key)
    if (group) group.push(a)
    else groups.set(key, [a])
  }
  return Array.from(groups, ([key, alarms]) => ({ key, alarms }))
}
