// @vitest-environment jsdom
import '@testing-library/jest-dom/vitest'
import { StrictMode } from 'react'
import { afterEach, beforeEach, expect, test, vi } from 'vitest'
import { act, cleanup, fireEvent, render, screen, within } from '@testing-library/react'
import { Tour } from '../src/learn/Tour'
import { Replay } from '../src/learn/Replay'
import { recordings, chapters, lessons, reading } from '../src/learn/lessons'

const motion = vi.hoisted(() => ({ reduced: false }))
vi.mock('../src/views/environment', () => ({
  savedMode: () => 'list', webglAvailable: () => false, useReducedMotion: () => motion.reduced,
}))
const button = name => screen.getByRole('button', { name })
const click = name => fireEvent.click(button(name))
const pass = seconds => act(() => vi.advanceTimersByTime(seconds * 1000))
const seek = second => fireEvent.change(screen.getByRole('slider'), { target: { value: String(second) } })
const props = { point: vi.fn(), inspect: vi.fn(), urgent: false, inspecting: false }
const hidden = () => {
  vi.spyOn(document, 'hidden', 'get').mockReturnValue(true)
  fireEvent(document, new Event('visibilitychange'))
}

beforeEach(() => {
  vi.useFakeTimers()
  vi.stubGlobal('fetch', vi.fn())
  vi.stubGlobal('AudioContext', vi.fn())
})
afterEach(() => {
  cleanup()
  vi.advanceTimersByTime(20) // Flush the 16.7 ms jsdom focus-fixup frame without advancing a playback tick.
  expect(vi.getTimerCount()).toBe(0)
  expect(fetch).not.toHaveBeenCalled()
  expect(AudioContext).not.toHaveBeenCalled()
  vi.useRealTimers()
  vi.unstubAllGlobals()
  vi.restoreAllMocks()
  vi.clearAllMocks()
  localStorage.clear()
  motion.reduced = false
})

test('tour visits seven stops without auto-inspection, resumes explicitly and finishes cleanly', () => {
  const first = render(<Tour {...props} />)
  click('Dismiss')
  expect(screen.queryByText(/Select a machine or follow the tour/)).toBeNull()
  click('Start tour')
  expect(button('Next')).toHaveFocus()
  expect(button('Previous')).toBeDisabled()
  pass(25)
  expect(props.point).toHaveBeenCalledOnce()
  click('Next')
  click('Next')
  click('Previous')
  click('Exit tour')
  expect(button('Resume tour')).toHaveFocus()
  first.unmount()
  render(<Tour {...props} />)
  expect(screen.queryByText(/Step 2/)).toBeNull()
  click('Resume tour')
  for (const [i, title] of ['Boiler', 'Turbine', 'Generator', 'Transformer', 'Grid delivery', 'AI monitoring'].entries()) {
    expect(screen.getByText(new RegExp('Step ' + (i + 2) + ' of 7.*' + title))).toBeVisible()
    if (i < 5) click('Next')
  }
  expect(props.inspect).not.toHaveBeenCalled()
  click('Finish tour')
  expect(button('Start tour')).toHaveFocus()
})

test('autoplay pauses on inspection, critical alerts and backgrounding without a catch-up queue', () => {
  const { rerender } = render(<StrictMode><Tour {...props} /></StrictMode>)
  click('Start tour')
  click('Autoplay')
  pass(12)
  expect(props.point).toHaveBeenLastCalledWith('BoilerSystem')
  click('Inspect Boiler')
  expect(props.inspect).toHaveBeenCalledWith('BoilerSystem', screen.getByRole('button', { name: 'Inspect Boiler' }))
  pass(30)
  expect(props.point).toHaveBeenCalledTimes(2)
  click('Autoplay')
  rerender(<StrictMode><Tour {...props} urgent /></StrictMode>)
  expect(button('Autoplay')).toBeDisabled()
  rerender(<StrictMode><Tour {...props} /></StrictMode>)
  pass(30)
  expect(props.point).toHaveBeenCalledTimes(2)
  click('Autoplay')
  hidden()
  pass(30)
  expect(props.point).toHaveBeenCalledTimes(2)
})

test('reduced motion, corrupt progress and blocked storage leave manual navigation available', () => {
  motion.reduced = true
  localStorage.setItem('ai-scada-tour-v1', '{"step":99,"dismissed":false}')
  vi.spyOn(Storage.prototype, 'setItem').mockImplementation(() => { throw new Error('blocked') })
  render(<Tour {...props} />)
  click('Start tour')
  expect(button('Autoplay')).toBeDisabled()
  click('Next')
  expect(screen.getByText(/Step 2 of 7/)).toBeVisible()
})

test('demo jumps rebuild sample history and preserve the missing interval after recovery', () => {
  render(<StrictMode><Replay mode="demo" /></StrictMode>)
  const nav = within(screen.getByRole('group', { name: 'Demo chapters' }))
  const buttons = nav.getAllByRole('button')
  expect(buttons).toHaveLength(5)
  for (const index of [4, 1, 3, 2, 0]) {
    fireEvent.click(buttons[index])
    expect(screen.getByRole('slider')).toHaveValue(String(chapters[index].at))
    expect(buttons[index]).toHaveAttribute('aria-pressed', 'true')
    expect(screen.getByText('Recorded at ' + chapters[index].at + ' s')).toBeVisible()
  }
  seek(54)
  expect(screen.queryByText(/Last fresh/)).toBeNull()
  seek(55)
  expect(screen.getByText(/Last fresh sample at 50 s/)).toBeVisible()
  expect(within(screen.getByRole('group', { name: 'Recorded readings' })).getAllByText('Unavailable')).toHaveLength(2)
  seek(85)
  expect(screen.getByText(/deterministic freshness rule/)).toBeVisible()
  seek(120)
  expect(screen.queryByText(/Last fresh/)).toBeNull()
  expect(screen.getByText(/Gaps mark samples/)).toBeVisible()
  expect(screen.queryByText(/Recorded warning/)).toBeNull()
  click('Restart')
  expect(screen.queryByText(/Gaps mark samples/)).toBeNull()
  expect(screen.getByRole('slider')).toHaveValue('0')
})

test('seeking keeps the chosen measurement and Reset restores the initial chart', () => {
  render(<Replay mode="practice" />)
  click('Meter failure')
  click(/Loss residual/)
  seek(11)
  expect(screen.getByRole('region', { name: 'Loss residual history' })).toHaveTextContent('Gaps mark samples')
  seek(24)
  expect(screen.getByRole('region', { name: 'Loss residual history' })).toHaveTextContent('Gaps mark samples')
  click('Reset')
  expect(screen.getByRole('region', { name: 'Net export history' })).toBeVisible()
})

test('one replay clock pauses on inspection and hidden tabs and stops at exactly 150 seconds', () => {
  render(<StrictMode><Replay mode="demo" /></StrictMode>)
  click('Play')
  pass(24)
  expect(button('Boiler')).toHaveAttribute('aria-pressed','true')
  click('Turbine')
  pass(12)
  expect(screen.getByRole('slider')).toHaveValue('24')
  click('Play')
  pass(126)
  expect(screen.getByRole('slider')).toHaveValue('150')
  expect(vi.getTimerCount()).toBe(0)
  click('Play again')
  pass(3)
  hidden()
  pass(10)
  expect(screen.getByRole('slider')).toHaveValue('3')
  expect(button('Play')).toBeVisible()
})

test.each(Object.keys(lessons))('practice %s resets the timeline, selection, notes and local alerts every time', id => {
  render(<Replay mode="practice" />)
  const lesson = lessons[id]
  click(lesson.name)
  click('Jump to event')
  expect(screen.getByText(lesson.event)).toBeVisible()
  click('Review outcome')
  click(lesson.choices[lesson.correct])
  expect(screen.getByRole('status')).toHaveTextContent(lesson.outcome)
  const readings = within(screen.getByRole('group', { name: 'Recorded readings' }))
  fireEvent.click(readings.getAllByRole('button')[1])
  for (let n = 0; n < 2; n++) {
    click('Reset')
    expect(screen.getByRole('slider')).toHaveValue('0')
    expect(readings.getAllByRole('button')[0]).toHaveAttribute('aria-pressed', 'true')
    expect(screen.queryByRole('status')).toBeNull()
    expect(screen.queryByText(/First out|Recorded warning|Corridor tripped|Last fresh sample/)).toBeNull()
    expect(screen.getByText(/Baseline\./)).toBeVisible()
  }
})

test('scenario switches discard a playing clock, and stale samples contain no held readings', () => {
  render(<Replay mode="practice" />)
  click('Meter failure')
  click('Play')
  pass(14)
  expect(screen.getByText(/Last fresh/)).toBeVisible()
  click('Emergency shutdown')
  pass(10)
  expect(screen.getByRole('slider')).toHaveValue('0')
  expect(screen.queryByText(/Last fresh/)).toBeNull()
  for (const frame of recordings.meter.frames.filter(f => f.age > 0)) {
    expect(frame.exportMW).toBeNull()
    expect(frame.residual).toBeNull()
    expect(reading({ ...frame, exportMW: 999 }, 'exportMW')).toBeNull()
  }
})

test('unmount cancels both pending autoplay and a playing replay before the next tick', () => {
  const tour = render(<Tour {...props} />)
  click('Start tour')
  click('Autoplay')
  tour.unmount()
  const demo = render(<Replay mode="demo" />)
  click('Play')
  demo.unmount()
  vi.advanceTimersByTime(20)
  expect(vi.getTimerCount()).toBe(0)
  pass(15)
  expect(props.point).toHaveBeenCalledOnce()
})
