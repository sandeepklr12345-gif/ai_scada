import { expect, test } from 'vitest'
import { heat } from '../src/components/plant/layers'

test('missing probes remain unavailable and measured zero survives', () => {
  expect(heat('BoilerSystem')).toBeNull()
  expect(heat('Generator', { generator_winding_temperature: NaN })).toBeNull()
  expect(heat('CoolingSystem', { cw_out: 40, cw_in: 0 }).value).toBe(0)
  expect(heat('CoalMill', { steam_temperature: 530 })).toBeNull()
})
test('only the colour is clamped', () => {
  const high = heat('BoilerSystem', { steam_temperature: 615 })
  expect(high.color).toBe(heat('BoilerSystem', { steam_temperature: 600 }).color)
  expect(high.value).toBe(615)
})
