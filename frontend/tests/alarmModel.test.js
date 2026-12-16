import { expect, test } from 'vitest'
import { acknowledgement, activeNotice, alarmGroups, alarmKey, priority, tripKey } from '../src/sim/alarmModel'

const incident = { subsystem: 'transformer_cooling', fault: 'cooler_supply_lost', occurrence: 3 }
const first = { id: 'gt_no_cooler', occurrence: 4, tag: 'gt_coolers_running', severity: 'WARNING',
  since_s: 6, state: 'ACTIVE', acknowledged: false, incident, text: 'No cooling' }
const second = { ...first, id: 'gt_cooler_not_running', tag: 'gt_coolers_mismatch',
  occurrence: 5, since_s: 7, acknowledged: true, text: 'Group stopped' }
const run = { run: 'r1', running: true, state: 'RUNNING', alarms: [first, second] }

test('only an explicit, matching causal link in one run creates an incident', () => {
  const group = (alarm, id = 'r1') => alarmGroups({ ...run, run: id, alarms: [first, alarm] }, 'All alarms')
  expect(group(second)).toHaveLength(1)
  expect(group(second)[0].alarms).toEqual([first, second])
  expect(group(second, 'r2')[0].key).not.toBe(group(second)[0].key)
  expect(group(second, '')).toHaveLength(2)
  for (const change of [{ incident: undefined }, { incident: { ...incident, occurrence: 1 } },
    { incident: { ...incident, fault: 'cooler_fails' } }, { incident: { ...incident, subsystem: 'oil' } },
    { tag: 'gt_export_age_s' }, { id: 'different' }, { occurrence: undefined }]) {
    expect(group({ ...second, ...change })).toHaveLength(2)
  }
})

test('critical priority survives acknowledgement, inactive alarms leave the banner, and a trip stays distinct', () => {
  const urgent = { ...second, severity: 'CRITICAL' }
  const state = { ...run, alarms: [first, urgent] }
  expect(activeNotice(state)).toMatchObject({ level: 3, alarm: urgent, count: 1 })
  expect(activeNotice({ ...state, alarms: [first, { ...urgent, state: 'CLEARED' }] }).level).toBe(2)
  expect(activeNotice({ ...state, running: false })).toBeNull()
  expect(activeNotice({ ...state, alarms: [] })).toBeNull()
  expect(priority({ ...first, severity: 'INFO', text: 'CRITICAL TRIP' })).toBe(1)
  const tripped = { ...state, state: 'TRIPPED', first_out: { id: 'gt_cooling_lost', occurrence: 6, text: 'Cooling lost' } }
  expect(activeNotice(tripped)).toMatchObject({ level: 3, key: tripKey(tripped), count: 2,
    equipment: 'StepUpTransformer', alarm: null })
  expect(activeNotice({ ...tripped, first_out: null }).title).toBe('Trip cause unavailable')
})

test('activation identity changes on recurrence or restart and never on acknowledgement', () => {
  const original = alarmKey('r1', first)
  expect(alarmKey('r1', { ...first, acknowledged: true })).toBe(original)
  expect(alarmKey('r1', { ...first, occurrence: 7 })).not.toBe(original)
  expect(alarmKey('r2', first)).not.toBe(original)
  expect(acknowledgement('r1', first)).toEqual({ run: 'r1', occurrence: 4, alarm: 'gt_no_cooler' })
  expect(acknowledgement('r1', { ...first, occurrence: undefined })).toEqual({ alarm: 'gt_no_cooler' })
})
