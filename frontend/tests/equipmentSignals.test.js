import { expect, test } from 'vitest'
import { equipmentAt } from '../src/components/plant/labels'
import { equipmentSignals } from '../src/sim/equipmentSignals'

const state = {
  running: true, state: 'RUNNING', machines: [], alarms: [], faults: [], tags: { gt_export_age_s: 0 },
}
const hot = {
  id: 'gt_winding_high', tag: 'gt_winding_c', text: 'Winding hot',
  severity: 'WARNING', state: 'ACTIVE', acknowledged: false,
}
const read = overrides => equipmentSignals({ ...state, ...overrides })

test('never chooses a machine from a threshold, free text, unrelated rule, or unauthorised ID', () => {
  const alarms = [
    { ...hot, id: 'unknown' }, { ...hot, tag: 'power' }, { ...hot, severity: 'INFO' },
    { ...hot, id: 'constructor' }, { ...hot, state: 'CLEARED' },
    { ...hot, id: 'feedwater_mismatch', tag: 'feedwater_mismatch' },
  ]
  const data = read({ alarms, faults: ['constructor', 'unknown'], tags: { gt_winding_c: 180 } })
  expect(data.markers).toEqual({})
  expect(data.signals).toEqual([])
})

test('instrument faults and a power discrepancy are not proof of transformer damage', () => {
  const alarms = [{ ...hot, id: 'gt_loss_unexplained', tag: 'gt_loss_margin_mw' }]
  expect(read({ alarms }).notes).toEqual(['Power difference detected. Cause unknown.'])
  for (const age of [undefined, -1, 3]) {
    const result = read({ faults: ['gt_export_meter_stale', 'gt_export_meter_bias', 'top_oil_sensor_drift'],
      tags: { gt_export_age_s: age, gt_export_mw: 450 }, alarms })
    expect(result.markers).toEqual({})
    expect(result.notes.join(' ')).not.toMatch(/power difference/i)
    expect(result.notes[0]).toContain(age === 3 ? 'Export meter stale' : 'Meter age unknown')
  }
  expect(read({ alarms: [hot], tags: { gt_export_age_s: 4 } }).markers.StepUpTransformer).toBe('Warning')
})

test('markers prioritise trips and critical alarms without combining individual events', () => {
  const data = {
    faults: ['cooler_fails', 'mill_blockage'], machines: [{ id: 'pump', failed: true, part: 'Seal' }],
    alarms: [hot, { ...hot, id: 'gt_top_oil_high', tag: 'gt_top_oil_c', severity: 'CRITICAL', acknowledged: true }],
    first_out: { id: 'gt_winding', text: 'Transformer winding high-high' },
  }
  const result = read({ ...data, state: 'TRIPPED' })
  expect(result.markers).toEqual({ StepUpTransformer: 'Trip', FeedwaterPump: 'Failed', CoalMill: 'Injected' })
  expect(result.signals.filter(s => s.id === 'StepUpTransformer').map(s => [s.kind, s.acknowledged]))
    .toEqual([['Trip', undefined], ['Critical', true], ['Warning', false], ['Injected', undefined]])
  expect(read(data).markers.StepUpTransformer).toBe('Critical')
  expect(read({ state: 'TRIPPED', first_out: { id: 'emergency_stop' } }).markers).toEqual({})
  expect(read({ state: 'TRIPPED', first_out: { id: 'generator_failed' } }).markers).toEqual({ Generator: 'Trip' })
})

test('no stale highlights after clearing, stopping, disconnection or a new run', () => {
  expect(read({ alarms: [{ ...hot, acknowledged: true }] }).markers.StepUpTransformer).toBe('Warning')
  expect(read({ alarms: [{ ...hot, state: 'CLEARED' }] }).markers).toEqual({})
  expect(read({ running: false, alarms: [hot], faults: ['tube_leak'] }).markers).toEqual({})
  expect(equipmentSignals(null).signals).toEqual([])
  expect(read({ run: 'new' }).markers).toEqual({})
})

test('hover walks up named equipment groups and stops at the most specific part', () => {
  const parent = { name: 'CoalHandlingSystem', parent: null }
  expect(equipmentAt({ name: '', parent: { name: 'CoalMill-2', parent } })).toBe('CoalMill')
  expect(equipmentAt({ name: 'FeedwaterPump-3', parent: null })).toBe('FeedwaterPump')
  expect(equipmentAt({ name: 'CoolerGroup-1', parent: { name: 'StepUpTransformer', parent: null } })).toBe('StepUpTransformer')
  expect(equipmentAt({ name: 'Plant yard', parent: null })).toBeNull()
})
