// @vitest-environment jsdom
import '@testing-library/jest-dom/vitest'
import { act, cleanup, fireEvent, render, renderHook, screen } from '@testing-library/react'
import { createRef } from 'react'
import { Vector3 } from 'three'
import { afterEach, expect, test, vi } from 'vitest'
import { PlantControls } from '../src/components/plant/PlantControls'
import { homePosition, homeTarget, centreOf } from '../src/components/plant/focus'
import { fits } from '../src/components/plant/labels'
import { refreshNow, useResource } from '../src/api/client'
import { overviewReadings } from '../src/home/overviewReadings'
import { PlantTools } from '../src/sim/PlantTools'

const scene = vi.hoisted(() => ({}))
vi.mock('@react-three/fiber', () => ({
  useFrame: draw => { scene.draw = draw }, useThree: () => scene,
}))
vi.mock('@react-three/drei', async () => {
  const { useImperativeHandle } = await import('react')
  return {
    OrbitControls({ ref }) {
      useImperativeHandle(ref, () => scene.orbit, [])
      return null
    },
  }
})

afterEach(() => {
  cleanup()
  vi.restoreAllMocks()
  vi.unstubAllGlobals()
  localStorage.clear()
  delete document.fullscreenEnabled
  delete document.fullscreenElement
  delete document.documentElement.requestFullscreen
  delete document.exitFullscreen
})

function mount(still = false) {
  const handle = createRef()
  scene.camera = { position: new Vector3(...homePosition) }
  scene.gl = { domElement: document.createElement('canvas') }
  scene.orbit = { target: new Vector3(...homeTarget), update: vi.fn() }
  scene.invalidate = vi.fn()
  render(<PlantControls cameraHandle={handle} still={still} gridFocus={false} />)
  return handle
}

test.each(['Escape', 'pointerdown'])('camera travel starts on request only and stops on %s', action => {
  const time = vi.spyOn(performance, 'now').mockReturnValue(0)
  const handle = mount()
  scene.draw()
  expect(scene.orbit.update).not.toHaveBeenCalled()
  handle.current.focus({ id: 'Generator' })
  time.mockReturnValue(120)
  scene.draw()
  const position = scene.orbit.target.clone()
  expect(position.x).toBeGreaterThan(0)
  expect(position.x).toBeLessThan(12.8)
  if (action === 'Escape') fireEvent.keyDown(window, { key: 'Escape' })
  else fireEvent.pointerDown(scene.gl.domElement)
  time.mockReturnValue(500)
  scene.draw()
  expect(scene.orbit.target).toEqual(position)
  handle.current.focus(null)
  time.mockReturnValue(880)
  scene.draw()
  expect(scene.orbit.target.toArray()).toEqual(homeTarget)
})

test('reduced motion focuses the requested pump immediately and respects instance selection', () => {
  const handle = mount(true)
  handle.current.focus({ id: 'FeedwaterPump', instance: 3 })
  expect(scene.orbit.target.x).toBeCloseTo(2.4)
  expect(centreOf({ id: 'CoalMill', instance: 1 })[2]).toBe(-2.65)
  expect(centreOf({ id: 'CoalMill', instance: 3 })[2]).toBe(2.65)
  scene.draw()
  expect(scene.orbit.update).toHaveBeenCalledOnce()
})

test('labels stay on screen and clear of the selected label', () => {
  const box = { x: 50, y: 25, w: 80, h: 16 }
  expect(fits(box, [], 100, 60)).toBe(true)
  expect(fits(box, [box], 100, 60)).toBe(false)
  expect(fits({ ...box, x: 70 }, [], 100, 60)).toBe(false)
  expect(fits({ ...box, y: 50 }, [box], 100, 60)).toBe(true)
})

test('restoring expanded layout never requests native fullscreen, and refusal is visible', async () => {
  document.fullscreenEnabled = true
  document.documentElement.requestFullscreen = vi.fn().mockRejectedValue(new Error('denied'))
  const view = render(<PlantTools overview />)
  fireEvent.click(screen.getByText('Expand plant'))
  view.unmount()
  render(<PlantTools overview />)
  expect(screen.getByText('Restore layout')).toBeVisible()
  expect(document.documentElement.requestFullscreen).not.toHaveBeenCalled()
  fireEvent.keyDown(document, { key: 'Escape' })
  expect(screen.getByText('Expand plant')).toBeVisible()
  fireEvent.click(screen.getByText('Enter fullscreen'))
  expect(await screen.findByRole('status')).toHaveTextContent('blocked')
  document.fullscreenElement = document.documentElement
  document.exitFullscreen = vi.fn()
  fireEvent(document, new Event('fullscreenchange'))
  fireEvent.click(screen.getByText('Exit fullscreen'))
  expect(document.exitFullscreen).toHaveBeenCalledOnce()
})

test('late replies cannot restore an old export value after a meter failure or disconnect', async () => {
  const requests = []
  const url = 'http://localhost/sim/state'
  const reply = (value, age) => ({ ok: true, json: async () => ({
    running: true, tags: { gt_export_mw: value, gt_export_age_s: age },
  }) })
  vi.stubGlobal('fetch', () => new Promise(resolve => requests.push(resolve)))
  const { result } = renderHook(() => overviewReadings(useResource(url, 60000))[0])
  refreshNow(url)
  await act(async () => requests[1](reply(390, 20)))
  expect(result.current.reason).toBe('Export meter stale')
  await act(async () => requests[0](reply(510, 0)))
  expect(result.current.value).toBeNull()
  refreshNow(url)
  await act(async () => requests[2]({ ok: false, status: 503 }))
  expect(result.current.reason).toBe('Disconnected')
  refreshNow(url)
  await act(async () => requests[3](reply(412, 0)))
  expect(result.current.value).toBe(412)
})
