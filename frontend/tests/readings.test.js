import { expect, test } from 'vitest'
import { overviewReadings } from '../src/home/overviewReadings'
import { meterIssue } from '../src/sim/telemetry'

const zones = ['Industrial', 'Commercial', 'Residential'].map((name, i) =>
  ({ name, connected: i > 0, demand_mw: [150, 90, 120][i] }))
const grid = { zones, export_mw: 888, line_loss_mw: 2, station_loss_mw: 1, feeder_loss_mw: 0.5 }
const state = { running: true, state: 'RUNNING', grid, tags: { power: 550, gt_export_mw: 440, gt_export_age_s: 0 } }
const read = data => overviewReadings({ status: 'ok', data })
const values = data => read(data).map(r => r.value)

test('uses the meter, includes isolated zone demand and sums only grid losses', () => {
  expect(values(state)).toEqual([440, 360, 3.5, 'Running'])
  expect(values({ ...state, grid: undefined })).toEqual([440, null, null, 'Running'])
  expect(values({ ...state, grid: { ...grid, feeder_loss_mw: NaN } })[2]).toBeNull()
  for (const partial of [[], null, zones.slice(1), [zones[0], zones[0], zones[2]],
    [{ ...zones[0], demand_mw: undefined }, ...zones.slice(1)]]) {
    expect(values({ ...state, grid: { ...grid, zones: partial } })[1]).toBeNull()
  }
})

test('zero and missing readings are distinct even when the grid calculates nonzero supply', () => {
  expect(values({ ...state, tags: { gt_export_mw: 0, gt_export_age_s: 0 },
    grid: { ...grid, zones: zones.map(z => ({ ...z, demand_mw: 0 })), line_loss_mw: 0, station_loss_mw: 0, feeder_loss_mw: 0 },
  })).toEqual([0, 0, 0, 'Running'])
  for (const gt_export_mw of [null, undefined, NaN, Infinity]) {
    expect(values({ ...state, tags: { ...state.tags, gt_export_mw } })[0]).toBeNull()
  }
})

test('unverified or stale age masks meter-dependent data until a fresh snapshot', () => {
  for (const gt_export_age_s of [null, undefined, -1, NaN, Infinity, 0.2, 5]) {
    const tags = { ...state.tags, gt_export_age_s }
    expect(values({ ...state, tags })).toEqual([null, 360, 3.5, 'Running'])
    for (const tag of ['gt_export_mw', 'gt_loss_residual_mw', 'gt_loss_margin_mw']) {
      expect(meterIssue(tag, tags)).toBeTruthy()
      expect(meterIssue(tag, state.tags)).toBeNull()
    }
  }
  expect(values(state)[0]).toBe(440)
})

test('a failed connection or stopped simulation is different from a simulated offline unit', () => {
  for (const status of ['loading', 'error']) {
    const readings = overviewReadings({ status })
    expect(readings.map(r => r.value)).toEqual([null, null, null, null])
    expect(readings[0].reason).toBe(status === 'error' ? 'Disconnected' : 'Connecting')
  }
  expect(values({ ...state, running: false })).toEqual([null, null, null, null])
  expect(values({ ...state, state: 'OFFLINE' })[3]).toBe('Offline')
  expect(values({ ...state, state: 'bad' })[3]).toBeNull()
  expect(values({ ...state, state: 'TRIPPED', paused: true })[3]).toBe('Tripped')
})
