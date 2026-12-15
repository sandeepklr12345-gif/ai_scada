// @vitest-environment jsdom
import '@testing-library/jest-dom/vitest'
import { afterEach, beforeEach, expect, test, vi } from 'vitest'
import { cleanup, fireEvent, render, screen } from '@testing-library/react'
import { ControlsView } from '../src/sim/ControlsView'
import { SimAlarmsView } from '../src/sim/SimAlarmsView'
import { PlantView } from '../src/sim/PlantView'
import { TopBar } from '../src/app/TopBar'
import { initialTheme } from '../src/design/theme'
import { seriesTags, isStale } from '../src/sim/telemetry'

const api = vi.hoisted(() => ({
  webgl: false, send: vi.fn(), read: vi.fn(), desk: vi.fn(), state: vi.fn(),
}))

vi.mock('../src/sim/client', async importActual => ({
  ...await importActual(), useSim: api.read, useSimState: api.state,
  useCommandDesk: api.desk, sendCommand: api.send,
}))
vi.mock('../src/views/environment', () => ({ useReducedMotion: () => false, webglAvailable: () => api.webgl, savedMode: () => 'list', saveMode: vi.fn() }))

vi.mock('../src/views/Plant3D', () => ({
  Plant3D: ({ onFail }) => <button onClick={() => onFail('context lost')}>Lose graphics context</button>,
}))

const ok = data => ({ status: 'ok', at: 0, data })
const loop = { id: 'load', title: 'Load', unit: 'MW', mode: 'AUTO', measured: 580,
  setpoint: 590, output: 75, output_name: 'Governor', setpoint_min: 280, setpoint_max: 600 }
const plant = { state: 'RUNNING', running: true, clock_s: 610, tags: {}, machines: [], alarms: [],
  valves: {}, loops: [loop], speed: 1, wear_factor: 1, breaker_closed: true }
const alarm = { id: 'a1', tag: 'pressure', text: 'High pressure', state: 'ACTIVE',
  acknowledged: false, since_s: 610, value: 18, limit: 17 }
const button = name => screen.getByRole('button', { name })

beforeEach(() => {
  api.send.mockResolvedValue(true)
  api.state.mockReturnValue(ok(plant))
  api.desk.mockReturnValue({ busy: false, operator: {
    role: 'OPERATOR', actions: ['mode', 'setpoint', 'output', 'acknowledge', 'emergency_stop'],
  } })
  api.read.mockReturnValue({ status: 'loading' })
})
afterEach(() => {
  cleanup()
  api.webgl = false
  vi.resetAllMocks()
  localStorage.clear()
})

test('manual output waits for a confirmed mode change and respects the start sequence', () => {
  const { rerender } = render(<ControlsView />)
  expect(button('AUTO')).toHaveAttribute('aria-pressed', 'true')
  fireEvent.click(button('MANUAL'))
  expect(api.send).toHaveBeenCalledWith('mode', { loop: 'load', mode: 'MANUAL' })
  expect(screen.queryByRole('textbox', { name: /Governor/ })).toBeNull()
  const manual = { ...plant, loops: [{ ...loop, mode: 'MANUAL' }] }
  api.state.mockReturnValue(ok(manual))
  rerender(<ControlsView />)
  expect(screen.getByRole('textbox', { name: /Governor/ })).toBeEnabled()
  api.state.mockReturnValue(ok({ ...manual, state: 'STARTING' }))
  rerender(<ControlsView />)
  expect(button('AUTO')).toBeDisabled()
  expect(button('AUTO').title).toMatch(/sequence/i)
  expect(screen.getByRole('textbox', { name: /Governor/ })).toBeDisabled()
})

test('invalid drafts are refused and decimal commas are supported', () => {
  render(<ControlsView />)
  const field = screen.getByRole('textbox')
  for (const value of [' ', 'NaN', '0x200', '1e3', '279', '601']) {
    fireEvent.change(field, { target: { value } })
    expect(button('Set')).toBeDisabled()
    fireEvent.submit(field.closest('form'))
  }
  expect(api.send).not.toHaveBeenCalled()
  fireEvent.change(field, { target: { value: '501,25' } })
  fireEvent.click(button('Set'))
  expect(api.send).toHaveBeenCalledWith('setpoint', { loop: 'load', value: 501.25 })
})

test('step buttons clamp both ends of the configured range', () => {
  const { rerender } = render(<ControlsView />)
  fireEvent.click(button('Load setpoint up 20 MW'))
  expect(api.send).toHaveBeenLastCalledWith('setpoint', { loop: 'load', value: 600 })
  api.state.mockReturnValue(ok({ ...plant, loops: [{ ...loop, setpoint: 285 }] }))
  rerender(<ControlsView />)
  fireEvent.click(button('Load setpoint down 20 MW'))
  expect(api.send).toHaveBeenLastCalledWith('setpoint', { loop: 'load', value: 280 })
})

test('whyNot explains role and login restrictions, without sending commands', () => {
  const { rerender } = render(<ControlsView />)
  expect(button('Pause')).toBeDisabled()
  expect(button('Pause').title).toMatch(/operator role/)
  api.desk.mockReturnValue({ operator: null, busy: false })
  rerender(<ControlsView />)
  expect(button('MANUAL').title).toMatch(/Sign in first/)
  fireEvent.click(button('MANUAL'))
  expect(api.send).not.toHaveBeenCalled()
})

test('emergency stop needs explicit confirmation', () => {
  render(<ControlsView />)
  fireEvent.click(button(/Emergency stop/))
  fireEvent.click(button('Cancel'))
  expect(api.send).not.toHaveBeenCalled()
  fireEvent.click(button(/Emergency stop/))
  fireEvent.click(button('Yes, trip'))
  expect(api.send).toHaveBeenCalledWith('emergency_stop', undefined)
})

test('an active alarm stays active until the service reports a change', () => {
  api.state.mockReturnValue(ok({ ...plant, alarms: [alarm] }))
  const { rerender } = render(<SimAlarmsView />)
  fireEvent.click(button(/Acknowledge:/))
  expect(api.send).toHaveBeenCalledWith('acknowledge', { alarm: 'a1' })
  expect(screen.getByText(/active . new/i)).toBeVisible()
  api.state.mockReturnValue(ok({ ...plant, alarms: [{ ...alarm, acknowledged: true }] }))
  rerender(<SimAlarmsView />)
  expect(screen.getByText(/active . acknowledged/i)).toBeVisible()
  expect(screen.queryByRole('button', { name: /Acknowledge:/ })).toBeNull()
})

test('event filters use service codes and leave the current alarm visible', () => {
  api.state.mockReturnValue(ok({ ...plant, alarms: [alarm] }))
  render(<SimAlarmsView />)
  fireEvent.click(button('Trip'))
  expect(api.read).toHaveBeenCalledWith('events?limit=200&kind=TRIP', expect.any(Number))
  expect(button('Trip')).toHaveAttribute('aria-pressed', 'true')
  expect(button('High pressure')).toBeVisible()
  api.read.mockClear()
  fireEvent.click(button('All'))
  expect(api.read).toHaveBeenCalledWith('events?limit=200', expect.any(Number))
})

test('the alarm dialog requests ten minutes before the incident', () => {
  api.state.mockReturnValue(ok({ ...plant, alarms: [alarm] }))
  render(<SimAlarmsView />)
  // jsdom exposes the dialog element without the browser's top-layer API.
  const dialog = document.querySelector('dialog')
  dialog.showModal = () => { dialog.open = true }
  fireEvent.click(button('High pressure'))
  expect(screen.getByRole('dialog')).toBeVisible()
  expect(api.read).toHaveBeenCalledWith('series?tags=pressure&minutes=10&points=400', 2000)
})

test('the transformer inspector withholds stale export and both derived values until fresh', () => {
  const readings = { gt_export_mw: 511, gt_loss_residual_mw: 19, gt_loss_margin_mw: 7 }
  const update = age => api.state.mockReturnValue(ok({ ...plant, tags: { ...readings, gt_export_age_s: age } }))
  update(1)
  const { rerender } = render(<PlantView />)
  fireEvent.click(button(/Step-up transformer/i))
  expect(screen.getAllByText('Export meter stale')).toHaveLength(3)
  expect(screen.queryByText(/^511/)).toBeNull()
  update(0)
  rerender(<PlantView />)
  expect(screen.queryByText('Export meter stale')).toBeNull()
  expect(screen.getByText(/^511/)).toBeVisible()
})

test('trend queries request age once and preserve independent measurements', () => {
  expect(seriesTags(['gt_export_mw', 'gt_export_age_s'])).toBe('gt_export_mw,gt_export_age_s')
  expect(isStale('gt_loss_margin_mw', { gt_export_age_s: 1 })).toBe(true)
  expect(isStale('gt_top_oil_c', { gt_export_age_s: 1 })).toBe(false)
})

test('light default respects a stored choice and navigation keeps the skip link', () => {
  expect(initialTheme()).toBe('light')
  localStorage.setItem('ai-scada-theme', 'dark')
  expect(initialTheme()).toBe('dark')
  const skip = vi.fn()
  render(<TopBar view="health" skipLabel="Skip to view" onSkip={skip} />)
  fireEvent.click(screen.getByText('Skip to view'))
  expect(skip).toHaveBeenCalledOnce()
  fireEvent.click(button('Menu'))
  expect(screen.getByText('Machine health')).toHaveAttribute('aria-current', 'page')
})

test('overview preserves selection across plant views and closes the inspector with Escape', () => {
  const { container } = render(<PlantView overview />)
  expect(screen.queryByLabelText('Equipment inspector')).toBeNull()
  const transformer = button('Inspect transformer')
  transformer.focus()
  fireEvent.click(transformer)
  expect(button('Close inspector')).toHaveFocus()
  expect(screen.getByText(/Raises voltage/)).toBeVisible()
  fireEvent.click(button('Drawing'))
  expect(screen.getByText(/Raises voltage/)).toBeVisible()
  fireEvent.click(button('List'))
  expect(container.querySelector('.vw-eqitem[aria-pressed=true]')).toHaveTextContent('Step-up transformer')
  fireEvent.keyDown(button('Close inspector'), { key: 'Escape' })
  expect(screen.queryByLabelText('Equipment inspector')).toBeNull()
  expect(transformer).toHaveFocus()
  expect(api.send).not.toHaveBeenCalled()
})

test('graphics loss falls back to the drawing and keeps the inspected machine', () => {
  api.webgl = true
  render(<PlantView overview />)
  fireEvent.click(button('3D'))
  fireEvent.click(button('Inspect transformer'))
  fireEvent.click(button('Lose graphics context'))
  expect(screen.getByText(/context lost/)).toBeVisible()
  expect(button('Drawing')).toHaveAttribute('aria-pressed', 'true')
  expect(screen.getByText(/Raises voltage/)).toBeVisible()
  expect(screen.queryByText('Focus camera')).toBeNull()
  expect(api.send).not.toHaveBeenCalled()
})

test('condition shortcuts preserve alarm evidence across list and drawing without a command', () => {
  const hot = { ...alarm, id: 'gt_winding_high', tag: 'gt_winding_c', severity: 'WARNING',
    text: 'Transformer winding hot', acknowledged: true }
  api.state.mockReturnValue(ok({ ...plant, faults: ['cooler_fails'], alarms: [hot], tags: { gt_export_age_s: 3 } }))
  const { rerender } = render(<PlantView overview />)
  const shortcut = button(/Warning .*Step-up transformer/)
  shortcut.focus()
  fireEvent.click(shortcut)
  expect(screen.getByText(/Transformer winding hot .*Acknowledged/)).toBeVisible()
  expect(screen.getByText(/Cooler group 1 failed/)).toBeVisible()
  expect(screen.getByText(/Export meter stale.*loss estimates are unavailable/)).toBeVisible()
  expect(screen.getAllByText('Export meter stale')).toHaveLength(3)
  fireEvent.click(button('Drawing'))
  expect(button(/Step-up transformer, Warning, show/)).toHaveAttribute('data-signal', 'Warning')
  api.state.mockReturnValue(ok(plant))
  rerender(<PlantView overview />)
  expect(screen.queryByRole('group', { name: 'Equipment conditions' })).toBeNull()
  expect(button(/Step-up transformer, show/)).not.toHaveAttribute('data-signal')
  expect(api.send).not.toHaveBeenCalled()
})

test('filtering an incident preserves each acknowledgement and sends only the chosen occurrence', () => {
  const incident = { subsystem: 'transformer_cooling', fault: 'cooler_supply_lost', occurrence: 3 }
  const a = { ...alarm, text: 'Cooler stopped', id: 'gt_cooler_not_running', tag: 'gt_coolers_mismatch',
    severity: 'WARNING', occurrence: 4, incident }
  const b = { ...alarm, text: 'Supply interrupted', id: 'gt_no_cooler', tag: 'gt_coolers_running',
    severity: 'CRITICAL', occurrence: 5, incident, acknowledged: true }
  const c = { ...alarm, state: 'CLEARED', occurrence: 6 }
  api.state.mockReturnValue(ok({ ...plant, run: 'r2', alarms: [a, b, c] }))
  api.send.mockResolvedValue(false)
  render(<SimAlarmsView />)
  expect(screen.getByText(/2 related alarms/)).toBeVisible()
  expect(screen.getByText('Critical')).toHaveClass('dx-state--l3')
  fireEvent.click(button('Acknowledged'))
  expect(button('Supply interrupted')).toBeVisible()
  expect(screen.queryByText('Cooler stopped')).toBeNull()
  fireEvent.click(button('Cleared'))
  expect(button('High pressure')).toBeVisible()
  expect(screen.queryByText('Supply interrupted')).toBeNull()
  fireEvent.click(button('New'))
  fireEvent.click(button(/Acknowledge: Cooler stopped/))
  expect(api.send).toHaveBeenCalledWith('acknowledge', { alarm: a.id, run: 'r2', occurrence: 4 })
  expect(api.send).toHaveBeenCalledOnce()
  expect(screen.getByText(/active . new/i)).toBeVisible()
})

test('an open trend never follows a later occurrence of the same rule', () => {
  const state = occurrence => ok({ ...plant, run: 'r1', alarms: [{ ...alarm, occurrence }] })
  api.state.mockReturnValue(state(91))
  const { rerender } = render(<SimAlarmsView />)
  const dialog = document.querySelector('dialog')
  dialog.showModal = () => { dialog.open = true }
  dialog.close = () => { dialog.open = false }
  fireEvent.click(button('High pressure'))
  expect(dialog.open).toBe(true)
  api.state.mockReturnValue(state(92))
  rerender(<SimAlarmsView />)
  expect(dialog.open).toBe(false)
  expect(api.send).not.toHaveBeenCalled()
})

test('session expiry removes drafts and guest write access, stopped simulation hides commands', () => {
  const { rerender } = render(<ControlsView />)
  fireEvent.change(screen.getByRole('textbox'), { target: { value: '551' } })
  api.desk.mockReturnValue({ busy: false, operator: null })
  rerender(<ControlsView />)
  expect(screen.getByRole('textbox')).toHaveValue('')
  expect(button('Set')).toBeDisabled()
  api.state.mockReturnValue(ok({ ...plant, running: false }))
  rerender(<ControlsView />)
  expect(screen.queryByRole('button', { name: 'Set' })).toBeNull()
  expect(api.send).not.toHaveBeenCalled()
})

test('a cleared reading is historical and a trend refuses samples from a different run', () => {
  api.state.mockReturnValue(ok({ ...plant, run: 'current', alarms: [{ ...alarm, state: 'CLEARED' }] }))
  const history = run => api.read.mockImplementation(path => path.startsWith('series?')
    ? ok({ run, rows: [{ clock_s: 605, pressure: 18 }, { clock_s: 610, pressure: 15 }] })
    : { status: 'loading' })
  history('old')
  const { rerender } = render(<SimAlarmsView />)
  const dialog = document.querySelector('dialog')
  dialog.showModal = () => { dialog.open = true }
  expect(screen.getByText('18 at clearance')).toBeVisible()
  fireEvent.click(button('High pressure'))
  expect(screen.getByText(/Insufficient verified readings/)).toBeVisible()
  history('current')
  rerender(<SimAlarmsView />)
  expect(screen.getByText('Value at clearance')).toBeVisible()
  expect(screen.queryByText('Value now')).toBeNull()
})
