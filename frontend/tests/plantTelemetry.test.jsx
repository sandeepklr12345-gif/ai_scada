// @vitest-environment jsdom
import { cleanup, renderHook } from '@testing-library/react'
import { afterEach, expect, test } from 'vitest'
import { current } from '../src/components/plant/drive'
import { plantEstimate } from '../src/sim/plantHealth'
import { useSceneDrive } from '../src/sim/useSceneDrive'

afterEach(cleanup)

const state = {
  running: true, run: 'live', clock_s: 125, state: 'RUNNING', speed: 1, paused: false,
  tags: { gt_input_mw: 300 }, valves: {}, breaker_closed: true,
  transformer: { energised: true, groups: [] },
  machines: [{ id: 'generator', failed: false, maintenance_hours_left: null }],
}
const estimate = { chance: { 720: 0 } }
const health = {
  run: 'live', data_mode: 'SIMULATED_PLANT', state: 'RUNNING', read_at_s: 120, clock_s: 124,
  machines: [{ id: 'generator', state: 'IN SERVICE', estimate }],
}

test('the inspector and overlay accept a current zero risk but reject retained estimates', () => {
  expect(plantEstimate(health, state, 'generator')).toBe(estimate)
  expect(plantEstimate(health, state, 'pump')).toBeNull()
  for (const change of [
    { run: 'previous' }, { data_mode: 'REPLAY' }, { blocked: 'load changed' },
    { missing: 'model unavailable' }, { read_at_s: 60 }, { read_at_s: null },
    { read_at_s: 126 }, { clock_s: 119 }, { state: 'TRIPPED' },
    { machines: [{ ...health.machines[0], state: 'FAILED' }] },
    { machines: [{ ...health.machines[0], estimate: { chance: { 720: 1.1 } } }] },
  ]) expect(plantEstimate({ ...health, ...change }, state, 'generator')).toBeNull()
  expect(plantEstimate(health, { ...state, state: 'TRIPPED' }, 'generator')).toBeNull()
  expect(plantEstimate(health, { ...state, machines: [{ id: 'generator', failed: true }] }, 'generator')).toBeNull()
})

test('bus pulses follow positive generator-side input only while connected and moving', () => {
  const { rerender, unmount } = renderHook(data => useSceneDrive(data), { initialProps: state })
  expect(current.electrical).toBe(0.5)
  // A stale export meter says nothing about the independent input meter.
  rerender({ ...state, tags: { ...state.tags, gt_export_age_s: 8 } })
  expect(current.electrical).toBe(0.5)
  for (const change of [
    { paused: true }, { running: false }, { breaker_closed: false },
    { transformer: { energised: false, groups: [] } }, { transformer: undefined },
    { tags: {} }, { tags: { gt_input_mw: NaN } }, { tags: { gt_input_mw: -1 } },
  ]) {
    rerender({ ...state, ...change })
    expect(current.electrical).toBe(0)
    rerender(state)
    expect(current.electrical).toBe(0.5)
  }
  rerender(null)
  expect(current.electrical).toBe(0)
  rerender(state)
  unmount()
  expect(current.electrical).toBe(0)
})
