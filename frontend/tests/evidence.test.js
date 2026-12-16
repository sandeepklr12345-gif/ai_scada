import { expect, test } from 'vitest'
import { answer, fallback, suggestions } from '../src/learn/questions'
import { glossary, searchTerms, termFor } from '../src/learn/glossary'
import { EQUIPMENT_ORDER } from '../src/views/plantData'
import { forecastEvidence } from '../src/sim/forecastEvidence'
import { customWindow, measured, samplePath, samples } from '../src/sim/history'

const state = { run: 'current', running: true, clock_s: 300, state: 'RUNNING', data_mode: 'SIMULATED_PLANT',
  alarms: [], machines: [], faults: [], tags: { gt_export_mw: 516, gt_export_age_s: 0, gt_loss_residual_mw: 0.1 } }

test('each machine has searchable context and suggestions resolved by the same matcher', () => {
  expect(new Set(glossary.map(t => t.title)).size).toBe(glossary.length)
  for (const id of EQUIPMENT_ORDER) {
    const term = termFor(id)
    expect(searchTerms(term.title)).toContain(term)
    expect(answer(suggestions(id)[0], null, [], id).text).toContain(term.definition)
    for (const q of suggestions(id)) expect(answer(q, state, [], id).text).not.toBe(fallback)
  }
  expect(searchTerms('GSU')).toContain(termFor('StepUpTransformer'))
  expect(answer('What does the GSU do?!', state, []).text).toContain('Raises voltage')
  for (const q of ['pump and turbine readings', 'turn off the turbine', 'reset trip', 'boilerplate', 'generator alarms stop', 'why did it explode']) {
    expect(answer(q, state, [], 'Generator').text).toBe(fallback)
  }
})

test('stale, missing and invalid meter ages suppress readings and residuals, zero stays meaningful', () => {
  const ask = (age, q = 'Net export', value = 516) => answer(q,
    { ...state, tags: { ...state.tags, gt_export_mw: value, gt_export_age_s: age } }, [])
  for (const age of [undefined, -1, 10, NaN, Infinity]) {
    expect(ask(age).text).not.toContain('516')
    expect(ask(age, 'power leakage').text).not.toContain('0.100')
    expect(ask(age).tag).toBe('gt_export_age_s')
  }
  expect(ask(10).text).toContain('290.0 s')
  expect(ask(0, 'Net export', 0).text).toContain('0.0 MW')
  expect(ask(0, 'transformer losses').text).toContain('cannot establish leakage')
  expect(ask(0).text).toContain('516.0 MW')
  for (const override of [{ running: false }, { data_mode: 'REPLAY' }, { run: '' }, { clock_s: NaN }]) {
    expect(answer('Net export', { ...state, ...override }, []).text).toContain('unavailable')
  }
})

test('answers never infer a causal relationship from an alarm description', () => {
  const alarm = { id: 'gt_winding_high', tag: 'gt_winding_c', severity: 'WARNING', state: 'ACTIVE', acknowledged: true, text: 'Winding hot' }
  const read = a => answer('Transformer alarms', { ...state, alarms: [a] }, [])
  expect(read(alarm).text).toContain('Winding hot (acknowledged)')
  expect(read({ ...alarm, id: 'unknown' }).text).not.toContain('Winding hot')
  expect(read({ ...alarm, state: 'CLEARED' }).text).not.toContain('Winding hot')
})

test('missing intervals, mismatched runs and stale exports are gaps in plotted samples', () => {
  const rows = [0, 10, 30, 40, 50, 60].map(clock_s => ({ clock_s, gt_export_mw: clock_s, gt_export_age_s: clock_s === 40 ? 5 : 0 }))
  const data = { run: 'r', sample_s: 10, rows }
  expect(samples(data, 'r2', 0, 50)).toEqual([])
  expect(samples(data, 'r', 30, 50)).toEqual(rows.slice(2, 5))
  const values = rows.map(row => measured(row, 'gt_export_mw'))
  expect(values).toEqual([0, 10, 30, null, 50, 60])
  expect(samplePath(rows, values, 10, i => i, v => v).match(/M/g)).toHaveLength(3)
  expect(measured({ power: NaN }, 'power')).toBeNull()
  expect(measured({ gt_export_mw: 33 }, 'gt_export_mw')).toBeNull()
})

test('custom ranges exclude future, reversed, empty and excessive windows', () => {
  expect(customWindow('1', '2.5', 180)).toEqual({ minutes: 1.5, until: 150 })
  for (const [a,b] of [['','1'], ['1','1'], ['-1','0'], ['3','2'], ['a','2'], ['0','1441']]) {
    expect(customWindow(a, b, 90000)).toBeNull()
  }
  expect(customWindow('1','4', 180)).toBeNull()
})

test('forecast estimates and warnings require the current running unit and a valid origin', () => {
  const f = { ...state, origin_clock_s: 280, step_minutes: 2, status: 'ready', warnings: [{}],
    tags: [{ id: 'power', now: 501, forecasts: [{ point: 501, source: 'PERSISTENCE' }] }] }
  expect(forecastEvidence(f, state)).toBe(f)
  expect(forecastEvidence({ ...f, run: 'older' }, state)).toBeNull()
  for (const change of [{ origin_clock_s: null }, { origin_clock_s: 302 }, { origin_clock_s: 180 },
    { status: 'model unavailable' }, { state: 'TRIPPED' }]) {
    expect(forecastEvidence({ ...f, ...change }, state)).toMatchObject({
      origin_clock_s: null, tags: [{ forecasts: [], now: null }], warnings: [],
    })
  }
})

test('a question about one instrument uses its tag, unit and actual alarm limit', () => {
  const reading = { ...state, tags: { gt_winding_c: 112 }, alarms: [
    { tag: 'gt_winding_c', text: 'Winding hot', limit: 110, state: 'ACTIVE' },
  ] }
  const result = answer('What is the transformer winding temperature?', reading,
    [{ id: 'gt_winding_c', unit: 'deg C', title: 'Winding' }])
  expect(result.tag).toBe('gt_winding_c')
  expect(result.text).toContain('112.00 deg C')
  expect(result.text).toContain('limit 110 deg C')
  expect(answer('Transformer temperature', reading, []).text).toBe(fallback)
})
