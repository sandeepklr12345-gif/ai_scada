import type { SimSeries } from '../sim/client'

/** Round axis values: steps of 1, 2, 2.5 or 5 times a power of ten. */
function niceTicks(lo: number, hi: number): number[] {
  const raw = (hi - lo) / 4
  const base = 10 ** Math.floor(Math.log10(raw))
  const step = [1, 2, 2.5, 5, 10].map((m) => m * base).find((s) => s >= raw) ?? raw
  const ticks: number[] = []
  for (let v = Math.ceil(lo / step) * step; v <= hi; v += step) ticks.push(Number(v.toFixed(6)))
  return ticks
}

export function powerChart(series: SimSeries | null) {
  const rows = (series?.rows ?? []).filter((row) => typeof row.power === 'number')
  if (rows.length < 2) return null
  const values = rows.flatMap((row) => [row.power, row.load_target]).filter((v): v is number => typeof v === 'number')
  const high = Math.max(...values)
  const low = Math.min(...values)
  const mid = (high + low) / 2
  // At least ±2 % of the level, so sensor noise on a steady unit reads as steady.
  const half = Math.max(((high - low) / 2) * 1.25, Math.abs(mid) * 0.02, 5)
  const lo = mid - half
  const hi = mid + half
  const t0 = rows[0].clock_s
  const span = Math.max(rows[rows.length - 1].clock_s - t0, 1)
  const x = (clock: number) => ((clock - t0) / span) * 100
  const y = (value: number) => 100 - ((value - lo) / (hi - lo)) * 100
  function line(key: 'power' | 'load_target') {
    let path = ''
    let move = true
    for (const row of rows) {
      const value = row[key]
      if (typeof value !== 'number') {
        move = true
        continue
      }
      path += `${move ? 'M' : 'L'}${x(row.clock_s).toFixed(2)},${y(value).toFixed(2)}`
      move = false
    }
    return path
  }
  return { rows, ticks: niceTicks(lo, hi), x, y, t0, span, targetPath: line('load_target'), powerPath: line('power') }
}
