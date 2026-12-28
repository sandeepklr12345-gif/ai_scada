import { POLL_LOG_MS } from './client'
import type { SimHealth, SimState } from './client'

// The advisor keeps the last estimate during trips and load changes. Both the
// inspector and the 3D layer must agree on whether it belongs to this run.
export function plantEstimate(health: SimHealth | null, data: SimState, machine?: string) {
  if (!machine || !data.running || data.state !== 'RUNNING' || !data.run ||
      !health || health.run !== data.run || health.data_mode !== 'SIMULATED_PLANT' ||
      health.state !== data.state || health.blocked || health.missing) return null

  const { read_at_s: origin, clock_s: sampled } = health
  // One simulated minute per estimate, plus one advisor tick and a health poll
  // in wall time. Pause freezes the simulation clock, including estimate age.
  const maxAge = 60 + (1 + POLL_LOG_MS / 1000) * data.speed
  if (origin === null || sampled === undefined || !Number.isFinite(origin) || origin < 0 ||
      !Number.isFinite(sampled) || !Number.isFinite(data.clock_s) || !Number.isFinite(maxAge) ||
      origin > sampled || origin > data.clock_s || Math.max(sampled, data.clock_s) - origin > maxAge) return null

  const live = data.machines.find(m => m.id === machine)
  if (!live || live.failed || live.maintenance_hours_left !== null) return null
  const entry = health.machines.find(m => m.id === machine)
  const estimate = entry?.estimate
  if (entry?.state !== 'IN SERVICE' || !estimate) return null
  const risk = estimate.chance['720']
  return Number.isFinite(risk) && risk >= 0 && risk <= 1 ? estimate : null
}
