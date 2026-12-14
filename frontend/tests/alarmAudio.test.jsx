// @vitest-environment jsdom
import '@testing-library/jest-dom/vitest'
import { StrictMode } from 'react'
import { act, cleanup, fireEvent, render, screen } from '@testing-library/react'
import { afterEach, beforeEach, expect, test, vi } from 'vitest'
import { AlarmSound, SoundControls } from '../src/sim/AlarmSound'
import { AlarmBanner } from '../src/sim/AlarmBanner'

const state = vi.hoisted(() => vi.fn())
vi.mock('../src/sim/client', () => ({ useSimState: state }))
const contexts = []
const voices = []
class Audio {
  constructor() { contexts.push(this) }
  state = 'running'
  currentTime = 6
  destination = {}
  close = vi.fn(async () => { this.state = 'closed' })
  createGain() {
    return { connect: vi.fn(), disconnect: vi.fn(), gain: { setValueAtTime: vi.fn(), linearRampToValueAtTime: vi.fn() } }
  }
  createOscillator() {
    const tone = { frequency: {}, start: vi.fn(), stop: vi.fn(), connect: vi.fn(), disconnect: vi.fn() }
    voices.push(tone)
    return tone
  }
}
const critical = occurrence => ({ id: 'a' + occurrence, text: 'Cause ' + occurrence, severity: 'CRITICAL',
  state: 'ACTIVE', acknowledged: false, occurrence, since_s: 1 })
const sample = (alarms = [], changes = {}) => ({ status: 'ok', at: new Date(),
  data: { run: 'r', running: true, data_mode: 'SIMULATED_PLANT', state: 'RUNNING', clock_s: 10, alarms, ...changes } })
const button = name => screen.getByRole('button', { name })
const toggle = () => fireEvent.click(button('Critical alarm sound'))
const unlock = () => fireEvent.keyDown(document, { key: 'Tab' })
function monitor(initial = sample()) {
  const ui = (current, live) => {
    state.mockReturnValue(current)
    return <StrictMode><AlarmSound live={live}>
      <SoundControls />
      {live && <AlarmBanner state={current} onJump={vi.fn()} />}
    </AlarmSound></StrictMode>
  }
  const { rerender } = render(ui(initial, true))
  return (current, live = true) => rerender(ui(current, live))
}

beforeEach(() => {
  vi.useFakeTimers()
  vi.stubGlobal('AudioContext', Audio)
  vi.stubGlobal('navigator', { locks: {
    request: vi.fn(async (_name, _options, callback) => callback({})),
  } })
})
afterEach(() => {
  cleanup()
  expect(vi.getTimerCount()).toBe(0)
  vi.useRealTimers()
  vi.unstubAllGlobals()
  vi.restoreAllMocks()
  localStorage.clear()
  contexts.length = voices.length = 0
})

test('strict mode, repeated polls, two criticals and a confirmed acknowledgement use one cadence', () => {
  const update = monitor(sample([critical(1)]))
  expect(contexts).toHaveLength(0)
  unlock()
  unlock()
  expect(contexts).toHaveLength(1)
  const both = [critical(1), critical(2), critical(3)]
  update(sample(both))
  expect(voices.map(v => v.frequency.value)).toEqual([660, 520])
  expect(voices[1].start).toHaveBeenCalledWith(6.25)
  act(() => vi.advanceTimersByTime(1500))
  update(sample(both))
  update(sample([critical(2), { ...critical(3), acknowledged: true }]))
  act(() => vi.advanceTimersByTime(1500))
  expect(voices).toHaveLength(4)
  update(sample([{ ...critical(2), acknowledged: true }]))
  expect(screen.queryByText('Silence')).toBeNull()
  expect(screen.getByRole('alert')).toHaveTextContent('Acknowledged')
  expect(voices.every(v => v.disconnect.mock.calls.length)).toBe(true)
  expect(navigator.locks.request).toHaveBeenCalledOnce()
})

test('Silence leaves visuals intact, new independent criticals ring, mute persists without backlog', () => {
  const update = monitor()
  fireEvent.click(document.body)
  update(sample([critical(4)]))
  fireEvent.click(button('Silence'))
  expect(screen.getByRole('alert')).toHaveTextContent('New')
  update(sample([critical(4)]))
  expect(voices).toHaveLength(2)
  update(sample([critical(4), critical(5)]))
  expect(voices).toHaveLength(4)
  toggle()
  expect(contexts[0].close).toHaveBeenCalledOnce()
  expect(localStorage.getItem('ai-scada-alarm-muted-v1')).toBe('1')
  update(sample([critical(6)]))
  toggle()
  update(sample([critical(6)]))
  expect(voices).toHaveLength(4)
  update(sample([critical(7)]))
  expect(voices).toHaveLength(6)
  update(sample(), false)
  expect(contexts[1].close).toHaveBeenCalledOnce()
  expect(screen.queryByText('Silence')).toBeNull()
  unlock()
  expect(contexts).toHaveLength(2)
  update(sample([critical(7)]))
  unlock()
  expect(voices).toHaveLength(6)
})

test('timeouts, disconnect, background tabs and stale replies stop or suppress audio until fresh events', () => {
  const update = monitor()
  unlock()
  const old = sample()
  act(() => vi.advanceTimersByTime(50))
  update(sample([critical(2)]))
  update(old)
  expect(button('Silence')).toBeVisible()
  act(() => vi.advanceTimersByTime(3500))
  expect(screen.getByText('Audio monitoring paused')).toBeVisible()
  update(sample([critical(3)]))
  expect(voices).toHaveLength(4)
  update(sample([critical(4)]))
  update({ status: 'error', message: 'timeout' })
  expect(screen.queryByText('Silence')).toBeNull()
  update(sample([critical(5)]))
  expect(voices).toHaveLength(6)
  update(sample([critical(6)]))
  const hidden = vi.spyOn(document, 'hidden', 'get').mockReturnValue(true)
  fireEvent(document, new Event('visibilitychange'))
  expect(screen.queryByText('Silence')).toBeNull()
  hidden.mockReturnValue(false)
  fireEvent(document, new Event('visibilitychange'))
  update(sample([critical(7)]))
  expect(voices).toHaveLength(8)
})

test('rejected resume, retry, suspension and unsupported playback leave the visual alarm available', async () => {
  vi.stubGlobal('AudioContext', class extends Audio {
    state = 'suspended'
    resume = () => Promise.reject(new Error('policy'))
  })
  const update = monitor()
  await act(async () => { unlock() })
  update(sample([critical(2)]))
  expect(screen.getByText('Audio blocked')).toBeVisible()
  expect(screen.getByRole('alert')).toHaveTextContent('Cause 2')
  vi.stubGlobal('AudioContext', Audio)
  fireEvent.click(button('Enable sound'))
  update(sample([critical(2)]))
  expect(voices).toHaveLength(0)
  update(sample([critical(3)]))
  act(() => { contexts[1].state = 'suspended'; contexts[1].onstatechange() })
  expect(screen.queryByText('Silence')).toBeNull()
  vi.stubGlobal('AudioContext', undefined)
  fireEvent.click(button('Enable sound'))
  expect(screen.getByText('Audio unavailable')).toBeVisible()
  expect(screen.getByRole('alert')).toHaveTextContent('Cause 3')
})

test('another tab holding the lock and a cancelled pending lock never produce late pulses', () => {
  const update = monitor()
  unlock()
  navigator.locks.request.mockImplementationOnce(async (_name, _options, callback) => callback(null))
  update(sample([critical(1)]))
  expect(screen.getByText('Another tab has audio priority')).toBeVisible()
  update(sample())
  let grant
  navigator.locks.request.mockImplementationOnce(async (_name, _options, callback) => { grant = callback })
  update(sample([critical(2)]))
  toggle()
  act(() => { grant({}) })
  expect(voices).toHaveLength(0)
})

test('a pending browser resume cannot revive a discarded context or replay missed events', async () => {
  let allow
  vi.stubGlobal('AudioContext', class extends Audio {
    state = 'suspended'
    resume = () => new Promise(resolve => { allow = resolve })
  })
  const update = monitor()
  unlock()
  update(sample([critical(2)]))
  vi.stubGlobal('AudioContext', Audio)
  fireEvent.click(button('Enable sound'))
  expect(contexts[0].close).toHaveBeenCalledOnce()
  await act(async () => { allow() })
  update(sample([critical(2)]))
  expect(voices).toHaveLength(0)
  update(sample([critical(3)]))
  expect(button('Silence')).toBeVisible()
})

test('a first-out trip rings until reset, with no audible replay on cross-tab unmute', () => {
  const update = monitor()
  const trip = occurrence => sample([], { state: 'TRIPPED', first_out: { id: 'overspeed', occurrence, text: 'Overspeed' } })
  unlock()
  update(trip(20))
  expect(button('Silence')).toBeVisible()
  update(sample([], { state: 'OFFLINE' }))
  expect(voices.every(v => v.disconnect.mock.calls.length)).toBe(true)
  update(trip(21))
  expect(voices).toHaveLength(4)
  const sync = value => fireEvent(window, new StorageEvent('storage', { key: 'ai-scada-alarm-muted-v1', newValue: value }))
  sync('1')
  expect(screen.getByText('Sound off')).toBeVisible()
  expect(screen.queryByText('Silence')).toBeNull()
  expect(screen.getByRole('alert')).toHaveTextContent('Overspeed')
  update(trip(22))
  sync('0')
  unlock()
  update(trip(22))
  expect(voices).toHaveLength(4)
})

test('without Web Locks only a focused tab may play and blur stops it', () => {
  vi.stubGlobal('navigator', {})
  const focused = vi.spyOn(document, 'hasFocus').mockReturnValue(false)
  const update = monitor()
  unlock()
  update(sample([critical(1)]))
  expect(voices).toHaveLength(0)
  focused.mockReturnValue(true)
  update(sample([critical(2)]))
  expect(button('Silence')).toBeVisible()
  fireEvent(window, new Event('blur'))
  expect(screen.queryByText('Silence')).toBeNull()
})
