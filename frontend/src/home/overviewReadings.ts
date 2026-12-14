import type { Resource } from '../api/client'
import type { SimState, UnitState } from '../sim/client'
import { meterIssue } from '../sim/telemetry'

const states: Record<UnitState, string> = {
  RUNNING: 'Running', STARTING: 'Starting', STOPPING: 'Stopping', TRIPPED: 'Tripped', OFFLINE: 'Offline',
}

// Same zone identities as scripts/simulator/grid.py. Reject partial or duplicate snapshots.
const zones = ['Industrial', 'Residential', 'Commercial']

function sumMW(values: number[]) {
  if (!values.every(value => Number.isFinite(value) && value >= 0)) return null
  const sum = values.reduce((total, value) => total + value, 0)
  return Number.isFinite(sum) ? sum : null
}

export function overviewReadings(state: Resource<SimState>) {
  const snapshot = state.status === 'ok' ? state.data : null
  const data = snapshot?.running ? snapshot : null
  const unavailable = state.status === 'error' ? 'Disconnected' : snapshot ? 'Simulator stopped' : 'Connecting'
  return plantReadings(data, unavailable)
}

export function plantReadings(data: SimState | null, unavailable = 'Unavailable') {
  const grid = data?.grid
  const tags = data?.tags
  const requested = grid?.zones
  const complete = Array.isArray(requested) && requested.length === zones.length &&
    zones.every(name => requested.some(zone => zone?.name === name))
  const demand = complete ? sumMW(requested.map(zone => zone.demand_mw)) : null
  const losses = grid ? sumMW([grid.line_loss_mw, grid.station_loss_mw, grid.feeder_loss_mw]) : null
  const issue = tags && meterIssue('gt_export_mw', tags)
  const net = tags && !issue && Number.isFinite(tags.gt_export_mw) ? tags.gt_export_mw : null
  const known = data && Object.hasOwn(states, data.state)
  const status = known ? states[data.state] : null
  return [
    { label: 'Net export', value: net, reason: issue ?? 'Meter unavailable', hint: 'Power leaving the plant' },
    { label: 'Local demand', value: demand, reason: 'Demand unavailable', hint: 'Power requested locally' },
    { label: 'Grid losses', value: losses, reason: 'Losses unavailable', hint: 'Modelled network losses' },
    { label: 'Plant state', value: status, reason: 'State unavailable',
      hint: data?.paused ? 'Simulation paused' : data?.stage ||
        (data?.breaker_closed === true ? 'Generator connected' : data?.breaker_closed === false ? 'Breaker open' : 'Breaker state unavailable') },
  ].map(reading => ({ ...reading, reason: data ? reading.reason : unavailable }))
}
