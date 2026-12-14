import type { SimSeries } from './client'
import { isStale } from './telemetry'
import { linePath } from '../views/chart'

export type Sample = SimSeries['rows'][number]

export function samples(series: SimSeries | null, run: string, from: number, to: number) {
  if (!series || !run || series.run !== run || !(series.sample_s > 0)) return []
  return series.rows.filter(row => Number.isFinite(row.clock_s) && row.clock_s >= from && row.clock_s <= to)
}

export function measured(row: Sample, tag: string) {
  const value = row[tag]
  return value != null && Number.isFinite(value) && !isStale(tag, row) ? value : null
}

// Never bridge skipped intervals. A thinned series can consist entirely of isolated dots.
export function samplePath(rows: Sample[], values: (number | null)[], period: number,
  x: (i: number) => number, y: (v: number) => number) {
  const connects = (i: number) => i > 0 && i < rows.length && values[i - 1] !== null &&
    values[i] !== null && rows[i].clock_s - rows[i - 1].clock_s === period
  const segments: string[] = []
  let first = 0
  for (let end = 1; end <= rows.length; end++) {
    if (connects(end)) continue
    if (values[first] !== null) {
      segments.push(linePath(values.slice(first, end), i => x(i + first), y) + (end - first === 1 ? 'h0.01' : ''))
    }
    first = end
  }
  return segments.join('')
}

export function customWindow(start: string, end: string, now: number) {
  if (!start.trim() || !end.trim()) return null
  const from = Number(start) * 60
  const to = Number(end) * 60
  if (![from, to].every(Number.isFinite) || from < 0 || to > now || to <= from || to - from > 86400) return null
  return { minutes: (to - from) / 60, until: to }
}
