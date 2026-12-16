// @vitest-environment jsdom
import '@testing-library/jest-dom/vitest'
import { afterEach, expect, test, vi } from 'vitest'
import { act, cleanup, fireEvent, render, screen } from '@testing-library/react'
import { TopBar } from '../src/app/TopBar'
import { readLayout, saveLayout } from '../src/app/layout'
import { lessonPages, researchPages, simulationPages } from '../src/app/route'
import Shell from '../src/app/Shell'

vi.mock('../src/views/environment', () => ({ useReducedMotion: () => false, webglAvailable: () => false, savedMode: () => 'list', saveMode: vi.fn() }))
const sim = vi.hoisted(() => ({ desk: vi.fn(), state: vi.fn(), write: vi.fn() }))
vi.mock('../src/sim/client', async original => ({
  ...await original(), useCommandDesk: sim.desk, useSimState: sim.state,
  useSim: () => ({ status: 'loading' }), sendCommand: sim.write,
}))
vi.mock('../src/api/client', async original => ({
  ...await original(), useResource: () => ({ status: 'loading' }),
}))

const header = view => <TopBar view={view} skipLabel="Skip" onSkip={vi.fn()} />
const button = name => screen.getByRole('button', { name })
const media = matches => {
  const query = Object.assign(new EventTarget(), { matches })
  vi.stubGlobal('matchMedia', () => query)
  return query
}

afterEach(() => {
  cleanup()
  vi.unstubAllGlobals()
  vi.restoreAllMocks()
  vi.clearAllMocks()
  localStorage.clear()
  history.replaceState(null, '', '/')
})

test('all 20 routes have a single destination and current page in each mode', () => {
  media(true)
  const routes = Object.keys({ ...simulationPages, ...researchPages, ...lessonPages })
  expect(routes).toHaveLength(20)
  const { container, rerender } = render(header('home'))
  for (const mode of ['Explorer', 'Operator']) {
    fireEvent.click(button(mode))
    for (const id of routes) {
      rerender(header(id))
      const links = container.querySelectorAll('nav a')
      expect([...links].map(a => a.hash).sort()).toEqual(routes.map(v => '#/' + v).sort())
      const active = container.querySelectorAll('[aria-current="page"]')
      expect(active).toHaveLength(1)
      expect(active[0].hash).toBe('#/' + id)
      expect(active[0].closest('details:not([open])')).toBeNull()
    }
  }
})

test('tablet drawer returns focus on Escape and closes on resize without changing desktop preference', () => {
  const query = media(false)
  render(header('home'))
  const menu = button('Menu')
  fireEvent.click(menu)
  expect(screen.getByText('Overview')).toHaveFocus()
  fireEvent.keyDown(document.activeElement, { key: 'Escape' })
  expect(menu).toHaveFocus()
  expect(menu).toHaveAttribute('aria-expanded', 'false')
  fireEvent.click(menu)
  act(() => { query.matches = true; query.dispatchEvent(new Event('change')) })
  expect(menu).toHaveAttribute('aria-expanded', 'true')
  fireEvent.click(menu)
  act(() => { query.matches = false; query.dispatchEvent(new Event('change')) })
  expect(menu).toHaveAttribute('aria-expanded', 'false')
  fireEvent.click(menu)
  fireEvent(window, new HashChangeEvent('hashchange'))
  expect(menu).toHaveAttribute('aria-expanded', 'false')
  expect(readLayout().collapsed).toBe(true)
})

test('layout accepts only display settings and works with blocked or corrupted storage', () => {
  const key = 'ai-scada-layout-v1'
  localStorage.setItem(key, '{')
  expect(readLayout()).toEqual({ mode: 'Explorer', collapsed: false })
  saveLayout({ mode: 'Operator', collapsed: true, token: 'discard', role: 'discard' })
  expect(JSON.parse(localStorage.getItem(key))).toEqual({ mode: 'Operator', collapsed: true })
  const blocked = () => { throw new Error('blocked') }
  vi.spyOn(Storage.prototype, 'getItem').mockImplementation(blocked)
  vi.spyOn(Storage.prototype, 'setItem').mockImplementation(blocked)
  render(header('plant'))
  fireEvent.click(button('Operator'))
  expect(button('Operator')).toHaveAttribute('aria-pressed', 'true')
})

const plant = { status: 'ok', at: new Date(0), data: {
  state: 'RUNNING', running: true, clock_s: 10, run: 'r1', alarms: [], loops: [],
  speed: 1, wear_factor: 1, tags: { power: 410 }, machines: [], faults: [], valves: {},
} }
const guest = { operator: null, busy: false, signIn: { busy: false, error: null } }

test('Operator display mode never unlocks guest commands and Research never mounts the command bar', () => {
  history.replaceState(null, '', '#/controls')
  sim.desk.mockReturnValue(guest)
  sim.state.mockReturnValue(plant)
  render(<Shell />)
  fireEvent.click(button('Operator'))
  expect(button(/Emergency stop/)).toBeDisabled()
  expect(button('Stop')).toBeDisabled()
  fireEvent.click(screen.getByText('Skip to the view'))
  expect(screen.getByRole('main')).toHaveFocus()
  history.replaceState(null, '', '#/lineage/a%2Fb')
  fireEvent(window, new HashChangeEvent('hashchange'))
  expect(screen.getByText('Research is locked')).toBeVisible()
  expect(screen.getByText(/live monitoring off/)).toBeVisible()
  expect(screen.queryByRole('button', { name: /Emergency stop/ })).toBeNull()
  expect(sim.write).not.toHaveBeenCalled()
})

test('signed-in users can cancel the existing emergency confirmation from Home without a write', () => {
  history.replaceState(null, '', '#/home')
  sim.desk.mockReturnValue({ ...guest, operator: { id: 'a', role: 'OPERATOR', name: 'Test', actions: ['emergency_stop'] } })
  sim.state.mockReturnValue(plant)
  const { rerender } = render(<Shell />)
  fireEvent.click(button(/Emergency stop/))
  fireEvent.keyDown(button('Cancel'), { key: 'Escape' })
  expect(button(/Emergency stop/)).toHaveFocus()
  fireEvent.click(button(/Emergency stop/))
  sim.state.mockReturnValue({ ...plant, data: { ...plant.data, state: 'OFFLINE' } })
  rerender(<Shell />)
  expect(screen.queryByText('Yes, trip')).toBeNull()
  expect(button(/Emergency stop/)).toBeDisabled()
  expect(sim.write).not.toHaveBeenCalled()
})

test('overview keeps trip cause and alarm route ahead of the scene without granting guest actions', async () => {
  history.replaceState(null, '', '#/home')
  sim.desk.mockReturnValue(guest)
  sim.state.mockReturnValue({ ...plant, data: { ...plant.data, state: 'TRIPPED', first_out: { text: 'High winding temperature' } } })
  render(<Shell />)
  const trip = screen.getByRole('link', { name: /High winding temperature/ })
  expect(trip).toHaveAttribute('href', '#/sim-alarms')
  const view = await screen.findByRole('button', { name: 'Inspect transformer' }, { timeout: 5000 })
  expect(trip.compareDocumentPosition(view) & Node.DOCUMENT_POSITION_FOLLOWING).toBeTruthy()
  expect(sim.write).not.toHaveBeenCalled()
})

test('acknowledged critical alert remains visible and Locate and Investigate are read-only', async () => {
  history.replaceState(null, '', '#/home')
  sim.desk.mockReturnValue(guest)
  const critical = { id: 'gt_winding_high', severity: 'CRITICAL', occurrence: 8, since_s: 7,
    tag: 'gt_winding_c', text: 'Winding hot', state: 'ACTIVE', acknowledged: true, value: 145, limit: 125 }
  sim.state.mockReturnValue({ ...plant, data: { ...plant.data, alarms: [critical] } })
  const { rerender } = render(<Shell />)
  expect(screen.getByRole('alert')).toHaveTextContent(/Critical .*Winding hot .*Acknowledged/)
  fireEvent.click(button('Locate Step-up transformer'))
  fireEvent(window, new HashChangeEvent('hashchange'))
  expect(await screen.findByText(/Raises voltage/, {}, { timeout: 5000 })).toBeVisible()
  expect(screen.getByRole('alert')).toBeVisible()
  fireEvent.click(button('Investigate'))
  fireEvent(window, new HashChangeEvent('hashchange'))
  expect(await screen.findByRole('region', { name: 'Investigation' }, { timeout: 5000 })).toHaveTextContent('Winding hot')
  expect(button('View alarm trend')).toBeVisible()
  expect(screen.queryByRole('button', { name: /Acknowledge:/ })).toBeNull()
  sim.state.mockReturnValue({ status: 'error', message: 'Disconnected', at: new Date() })
  rerender(<Shell />)
  expect(screen.getByText(/Alarm monitoring unavailable/)).toBeVisible()
  expect(screen.queryByText('Winding hot')).toBeNull()
  expect(sim.write).not.toHaveBeenCalled()
})

test('public lesson routes unmount the live command surface and leave research locked', async () => {
  history.replaceState(null, '', '#/controls')
  sim.desk.mockReturnValue({ ...guest, operator: { id: 'a', role: 'OPERATOR', name: 'Test', actions: ['emergency_stop'] } })
  sim.state.mockReturnValue(plant)
  render(<Shell />)
  expect(button(/Emergency stop/)).toBeEnabled()
  const change = hash => {
    history.replaceState(null, '', hash)
    fireEvent(window, new HashChangeEvent('hashchange'))
  }
  change('#/practice')
  expect(await screen.findByText('Demand ramp', { selector: 'button' }, { timeout: 5000 })).toBeVisible()
  expect(screen.getByText('Practice replay')).toBeVisible()
  expect(screen.queryByRole('button', { name: /Emergency stop|Critical alarm sound/ })).toBeNull()
  fireEvent.click(button('Emergency shutdown'))
  fireEvent.click(button('Jump to event'))
  expect(screen.getByText(/First out.*Emergency stop/)).toBeVisible()
  change('#/demo')
  expect(screen.getByText('Demo replay')).toBeVisible()
  expect(screen.getByText(/Live monitoring and sound are off/)).toBeVisible()
  expect(screen.queryByText(/First out.*Emergency stop/)).toBeNull()
  expect(sim.state).toHaveBeenLastCalledWith(false)
  change('#/overview')
  expect(screen.getByText('Research is locked')).toBeVisible()
  change('#/controls')
  expect(button(/Emergency stop/)).toBeEnabled()
  expect(sim.write).not.toHaveBeenCalled()
})

test('closing an inspection returns to the tour, and the drawing has a keyboard scroll target', async () => {
  history.replaceState(null, '', '#/home')
  sim.desk.mockReturnValue(guest)
  sim.state.mockReturnValue(plant)
  render(<Shell />)
  fireEvent.click(await screen.findByRole('button', { name: 'Start tour' }, { timeout: 5000 }))
  const opener = button('Inspect Generator')
  opener.focus()
  fireEvent.click(opener)
  const close = button('Close inspector')
  expect(close).toHaveFocus()
  fireEvent.keyDown(close, { key: 'Escape' })
  expect(opener).toHaveFocus()
  fireEvent.click(opener)
  fireEvent.click(button('Close inspector'))
  expect(opener).toHaveFocus()
  fireEvent.click(button('Drawing'))
  expect(screen.getByRole('region', { name: 'Plant drawing' })).toHaveAttribute('tabindex', '0')
  expect(sim.write).not.toHaveBeenCalled()
})

test('compact Home keeps recorded learning reachable through a simulator outage', async () => {
  media(false)
  history.replaceState(null, '', '#/home')
  sim.desk.mockReturnValue(guest)
  sim.state.mockReturnValue({ status: 'error', message: 'offline' })
  const { rerender } = render(<Shell />)
  expect(screen.getByText('Simulator unavailable')).toBeVisible()
  expect(screen.getAllByText('Disconnected')).toHaveLength(4)
  expect(screen.getByText(/Alarm monitoring unavailable/)).toBeVisible()
  expect(screen.getByRole('link', { name: 'Demo mode' })).toHaveAttribute('href', '#/demo')
  expect(screen.getByRole('link', { name: 'Practice scenarios' })).toHaveAttribute('href', '#/practice')
  expect(screen.getByText(/Replays pause live monitoring/)).toBeVisible()
  sim.state.mockReturnValue(plant)
  rerender(<Shell />)
  const tour = await screen.findByRole('button', { name: 'Start tour' }, { timeout: 5000 })
  const demo = screen.getByRole('link', { name: 'Demo mode' })
  expect(tour.compareDocumentPosition(demo) & Node.DOCUMENT_POSITION_FOLLOWING).toBeTruthy()
  expect(sim.write).not.toHaveBeenCalled()
})
