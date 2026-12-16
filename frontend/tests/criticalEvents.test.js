import { expect, test } from 'vitest'
import { criticalEvents } from '../src/sim/criticalEvents'

const unit = { data_mode: 'SIMULATED_PLANT', run: 'a', clock_s: 3, running: true, state: 'RUNNING', alarms: [] }
const alarm = (occurrence, extra = {}) => ({
  occurrence, id: 'alarm' + occurrence, state: 'ACTIVE', severity: 'CRITICAL', acknowledged: false, ...extra,
})
const next = (prior, alarms, changes = {}, enabled = true) => criticalEvents(prior, { ...unit, alarms, ...changes }, enabled)
const empty = next(null, [])

test('first snapshot, old events, other sources, warnings and unverified identities cannot ring', () => {
  expect(next(null, [alarm(10)]).ringing.size).toBe(0)
  for (const data_mode of ['REPLAY', 'DEMO', undefined]) {
    expect(next(empty, [alarm(1)], { data_mode })).toBeNull()
  }
  const quiet = next(empty, [alarm(1, { severity: 'WARNING' }), alarm(2, { acknowledged: true }),
    alarm(3, { severity: 'INFO', text: 'TRIP' }), alarm(4, { state: 'CLEARED' }), alarm(0), alarm(undefined)],
  { advice: [{ level: 'HUMAN_ONLY' }], grid: { tripped: true } })
  expect(quiet.ringing.size).toBe(0)
  expect(next(quiet, [alarm(1)], { clock_s: 2 })).toBe(quiet)
  expect(next(quiet, [alarm(2), alarm(4)]).ringing.size).toBe(0)
  expect(next(quiet, [alarm(1)]).ringing).toEqual(new Set([1]))
  expect(next(quiet, [alarm(5)], { run: 'b' }).ringing.size).toBe(0)
  expect(next(quiet, [alarm(5)], { running: false })).toBeNull()
})

test('only active unacknowledged occurrences remain eligible across polls', () => {
  const pair = [alarm(6), alarm(7, { severity: 'HUMAN_ONLY' })]
  const current = next(empty, pair)
  expect(current.ringing).toEqual(new Set([6, 7]))
  expect(next(current, pair).ringing).toEqual(current.ringing)
  const remaining = next(current, [alarm(6, { acknowledged: true }), pair[1]])
  expect(remaining.ringing).toEqual(new Set([7]))
  const cleared = next(remaining, [alarm(7, { state: 'CLEARED' })])
  expect(next(cleared, pair).ringing.size).toBe(0)
  expect(next(cleared, [alarm(8, { id: 'alarm7' })]).ringing).toEqual(new Set([8]))
  const muted = next(current, pair, {}, false)
  expect(next(muted, pair).ringing.size).toBe(0)
})

test('a trip needs a verified first-out event and duplicate representations coalesce', () => {
  const trip = { state: 'TRIPPED', first_out: { id: 'overspeed', occurrence: 12 } }
  expect(next(empty, [], { state: 'TRIPPED' }).ringing.size).toBe(0)
  expect(next(null, [], trip).ringing.size).toBe(0)
  const active = next(empty, [alarm(12)], trip)
  expect(active.ringing).toEqual(new Set([12]))
  expect(next(active, [], trip).ringing).toEqual(new Set([12]))
  expect(next(active, []).ringing.size).toBe(0)
})
