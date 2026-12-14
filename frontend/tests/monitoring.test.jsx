// @vitest-environment jsdom
import '@testing-library/jest-dom/vitest'
import { act, cleanup, fireEvent, render, screen, within } from '@testing-library/react'
import { afterEach, beforeEach, expect, test, vi } from 'vitest'
import { Info, Learning, LearnButton } from '../src/learn/Learning'
import { termFor } from '../src/learn/glossary'
import { TrendsView } from '../src/sim/TrendsView'
import { SimForecastView } from '../src/sim/ForecastView'

const api = vi.hoisted(() => ({ state: vi.fn(), get: vi.fn(), send: vi.fn() }))
vi.mock('../src/sim/client', async original => ({
  ...await original(), useSim: api.get, useSimState: api.state, sendCommand: api.send,
}))
const ok = data => ({ status: 'ok', at: new Date(), data })
const state = { run: 'r', clock_s: 180, running: true, state: 'RUNNING', data_mode: 'SIMULATED_PLANT',
  alarms: [], faults: [], machines: [], tags: { gt_export_mw: 495, gt_export_age_s: 0 } }
const tags = [
  { id: 'power', title: 'Generator output', unit: 'MW', setpoint: 'load_setpoint' },
  { id: 'gt_export_mw', title: 'Export', unit: 'MW' },
]
const series = { run: 'r', sample_s: 10, rows: [60, 80, 90].map(clock_s => ({
  clock_s, power: clock_s, load_setpoint: 100, gt_export_mw: clock_s === 80 ? 999 : 495,
  gt_export_age_s: clock_s === 80 ? 2 : 0,
})) }
const get = path => {
  if (path === 'tags') return ok({ tags })
  if (path?.startsWith('events?')) return ok({ run: 'r', events: [{ id: 7, clock_s: 75, kind: 'TRIP', text: 'First trip' }] })
  if (path?.startsWith('series?')) return ok(series)
  return { status: 'loading' }
}
const click = name => fireEvent.click(screen.getByRole('button', { name }))
beforeEach(() => {
  api.state.mockReturnValue(ok(state))
  api.get.mockImplementation(get)
})
afterEach(() => {
  cleanup()
  expect(api.send).not.toHaveBeenCalled()
  vi.useRealTimers()
  vi.resetAllMocks()
  localStorage.clear()
})

test('keyboard and table use the exact same timestamps, leaving stale and missing samples blank', () => {
  const { container } = render(<TrendsView target="gt_export_mw" />)
  const charts = screen.getByRole('group', { name: 'Linked charts' })
  fireEvent.keyDown(charts, { key: 'ArrowLeft' })
  expect(screen.getByText('Inspecting 00:01:20')).toBeVisible()
  expect(screen.getByText('Export meter stale')).toBeVisible()
  expect(container.querySelectorAll('.fc-cross')).toHaveLength(2)
  click('Show table')
  const table = screen.getByRole('table')
  expect(table).not.toHaveTextContent('999')
  expect(table).toHaveTextContent('Generator output setpoint')
  expect(table.querySelector('[aria-current=true]')).toHaveTextContent('Export meter stale')
  fireEvent.click(within(table).getByText('00:01:00'))
  expect(screen.getByText('Inspecting 00:01:00')).toBeVisible()
  fireEvent.click(screen.getByText(/Event timeline/))
  click('00:01:15')
  expect(screen.getByText('Inspecting 00:01:15')).toBeVisible()
  expect(screen.getAllByText('No sample').length).toBeGreaterThan(1)
  fireEvent.keyDown(charts, { key: 'Escape' })
  expect(screen.queryByText(/Inspecting/)).toBeNull()
  expect(api.get.mock.calls.some(([path]) => path.includes('gt_export_age_s'))).toBe(true)
})

test('hold and custom ranges affect read paths only and reject future samples', () => {
  render(<TrendsView />)
  click('Hold window')
  expect(api.get.mock.calls.some(([path]) => path.endsWith('&until_s=180'))).toBe(true)
  click('Custom')
  fireEvent.change(screen.getByLabelText('To minute'), { target: { value: '9' } })
  click('Apply range')
  expect(screen.getByRole('alert')).toHaveTextContent('increasing')
  fireEvent.change(screen.getByLabelText('To minute'), { target: { value: '2' } })
  click('Apply range')
  expect(api.get.mock.calls.some(([path]) => path.includes('minutes=2&points=1000&until_s=120'))).toBe(true)
  click('Live')
  expect(screen.getByRole('button', { name: 'Live' })).toHaveAttribute('aria-pressed','true')
})

test('guide follows live evidence, expires during a stalled poll, dismisses and restores focus', () => {
  vi.useFakeTimers()
  const ui = <Learning live><LearnButton label="Ask the plant" /></Learning>
  const { rerender } = render(ui)
  click('Ask the plant')
  click('Net export')
  expect(screen.getByText(/495.0 MW/)).toBeVisible()
  act(() => vi.advanceTimersByTime(3501))
  expect(screen.queryByText(/495.0 MW/)).toBeNull()
  api.state.mockReturnValue(ok({ ...state, tags: { ...state.tags, gt_export_age_s: 5 } }))
  rerender(<Learning live><LearnButton label="Ask the plant" /></Learning>)
  expect(screen.getByText(/Last meter sample/)).toBeVisible()
  expect(screen.getByText('View trend')).toHaveAttribute('href', '#/trends/gt_export_age_s')
  fireEvent.change(screen.getByRole('textbox'), { target: { value: 'stop generator' } })
  click('Ask')
  expect(screen.getByText(/Which would you like/)).toBeVisible()
  fireEvent.keyDown(screen.getByRole('textbox'), { key: 'Escape' })
  expect(screen.getByText('Ask the plant')).toHaveFocus()
  rerender(<Learning live={false}><LearnButton label="Ask the plant" /></Learning>)
  expect(screen.queryByText('Ask the plant')).toBeNull()
})

test('glossary search and dismissible info share one definition', () => {
  const term = termFor('StepUpTransformer')
  render(<Learning live><LearnButton label="Glossary" glossary /><Info term={term} /></Learning>)
  click('Explain Step-up transformer')
  expect(screen.getByRole('note')).toHaveTextContent(term.definition)
  fireEvent.keyDown(screen.getByText('i'), { key: 'Escape' })
  expect(screen.queryByRole('note')).toBeNull()
  click('Glossary')
  fireEvent.change(screen.getByRole('searchbox'), { target: { value: 'gsu' } })
  expect(screen.getByRole('complementary')).toHaveTextContent(term.definition)
  click('Explore Step-up transformer')
  expect(screen.getByText('Step-up transformer alarms')).toBeVisible()
})

test('a stopped model cannot display an old estimate or a false all-clear', () => {
  api.get.mockImplementation(path => path === 'forecast' ? ok({
    ...state, model: 'Linear regression', status: 'model stopped', origin_clock_s: 160, step_minutes: 2,
    warnings: [], horizons_minutes: [2, 10, 30], limits: {}, tags: [{ ...tags[0], live: [], now: 987, forecasts: [{ point: 987, minutes: 2 }] }],
  }) : get(path))
  render(<SimForecastView />)
  expect(screen.getByText('Forecast warnings unavailable.')).toBeVisible()
  expect(screen.queryByText(/987/)).toBeNull()
  expect(screen.queryByText(/No forecast crosses/)).toBeNull()
})
