import { useState } from 'react'
import type { DecisionEventRow } from '../api/types'
import type { DecisionEvent, Level } from '../design/components'
import { replayTime } from '../app/format'

const LEVELS: Record<string, Level> = { LEVEL_1: 1, LEVEL_2: 2, LEVEL_3: 3 }

/** A stored decision event as the design components take it. A part the server could not read stays null; the stored text is kept. */
export function toEvent(row: DecisionEventRow): DecisionEvent {
  const { level, action, reason } = row.decision
  return {
    time: replayTime(row.timestamp) ?? row.timestamp,
    level: level ? (LEVELS[level] ?? null) : null,
    action,
    reason,
    status: row.status,
    raw: row.description,
    id: row.event_id,
  }
}

/** True once a different event has become the latest after the first one was seen, so a window lights up when something new arrives, not when the page opens. */
export function useArrival(key: string | null): boolean {
  const [seen, setSeen] = useState<{ key: string | null; arrived: boolean }>({ key, arrived: false })
  if (seen.key !== key) setSeen({ key, arrived: seen.key !== null && key !== null })
  return seen.arrived
}

export const eventKey = (event: DecisionEvent | null): string | null => (event ? `${event.time}|${event.action}|${event.level}` : null)

export const isLit = (event: DecisionEvent): event is DecisionEvent & { level: 2 | 3 } => event.level === 2 || event.level === 3

/** The newest stored event that carries a level of 2 or 3, which is what the annunciator window can show. */
export function latestLit(rows: readonly DecisionEventRow[]): (DecisionEvent & { level: 2 | 3 }) | null {
  for (const row of rows) {
    const event = toEvent(row)
    if (isLit(event)) return event
  }
  return null
}
