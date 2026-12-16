import type { SimForecast, SimState } from './client'

// Forecast origins are simulated two-minute means. A stopped model can still
// return its last numbers, which should never be presented as a new prediction.
export function forecastEvidence(raw: SimForecast | null, data: SimState | null) {
  if (!raw || !data?.running || !data.run || raw.run !== data.run || raw.data_mode !== 'SIMULATED_PLANT') return null
  const origin = raw.origin_clock_s
  const valid = data.state === 'RUNNING' && raw.state === data.state && origin !== null &&
    Number.isFinite(origin) && origin >= 0 && origin <= raw.clock_s && origin <= data.clock_s &&
    Math.max(data.clock_s, raw.clock_s) - origin < raw.step_minutes * 60
  if (raw.status === 'ready' && valid) return raw
  return {
    ...raw, status: raw.status === 'ready' ? 'waiting for a current forecast' : raw.status,
    origin_clock_s: null, warnings: [],
    tags: raw.tags.map(tag => ({ ...tag, now: null, forecasts: [] })),
  }
}
