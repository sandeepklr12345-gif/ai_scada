import type { SimState } from './client'
import { priority, validOccurrence } from './alarmModel'

// The simulator assigns a unique event sequence within each run. Limit memory to the
// current snapshot and a high-water mark, including acknowledged and cleared alarms.
export type CriticalEvents = {
  run: string
  clock: number
  latest: number
  lower: Set<number>
  ringing: Set<number>
}

export function criticalEvents(previous: CriticalEvents | null, data: SimState, enabled: boolean): CriticalEvents | null {
  if (data.data_mode !== 'SIMULATED_PLANT' || !data.running || !data.run || !Number.isFinite(data.clock_s)) return null
  const prior = previous?.run === data.run ? previous : null
  if (prior && data.clock_s < prior.clock) return prior
  const next: CriticalEvents = {
    run: data.run, clock: data.clock_s, latest: prior?.latest ?? 0, lower: new Set(), ringing: new Set(),
  }

  function observe(seq: number, eligible: boolean) {
    next.latest = Math.max(next.latest, seq)
    if (enabled && prior && eligible &&
      (seq > prior.latest || prior.lower.has(seq) || prior.ringing.has(seq))) next.ringing.add(seq)
  }

  // Only the live /sim/state alarm array carries authoritative severities.
  // Never consider advice, descriptions, decision rows or the event log.
  for (const alarm of data.alarms) {
    const seq = alarm.occurrence
    if (!alarm.id || !validOccurrence(seq)) continue
    const fresh = alarm.state === 'ACTIVE' && alarm.acknowledged === false
    const critical = priority(alarm) === 3
    if (fresh && (alarm.severity === 'WARNING' || alarm.severity === 'INFO')) next.lower.add(seq)
    observe(seq, fresh && critical)
  }
  const trip = data.first_out
  if (data.state === 'TRIPPED' && trip?.id && validOccurrence(trip.occurrence)) observe(trip.occurrence, true)
  return next
}
