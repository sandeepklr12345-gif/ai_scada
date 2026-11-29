/* Shared by the charts: a round axis scale, and a line that breaks where a value is missing. */

export function niceScale(min: number, max: number, target = 5): { lo: number; hi: number; ticks: number[] } {
  const span = max > min ? max - min : 1
  const raw = span / target
  const mag = 10 ** Math.floor(Math.log10(raw))
  const step = ([1, 2, 5, 10].map((m) => m * mag).find((s) => s >= raw) ?? raw)
  const lo = Math.floor((max > min ? min : min - 0.5) / step) * step
  const hi = Math.ceil((max > min ? max : max + 0.5) / step) * step
  const ticks: number[] = []
  for (let v = lo; v <= hi + step / 2; v += step) ticks.push(Number(v.toFixed(10)))
  return { lo, hi, ticks }
}

/** 'M x y L x y …', with a new subpath wherever a value is missing, so a gap in the forecast is a gap in the line. */
export function linePath(values: readonly (number | null)[], x: (i: number) => number, y: (v: number) => number): string {
  let d = ''
  let open = false
  values.forEach((v, i) => {
    if (v === null) {
      open = false
      return
    }
    d += `${open ? 'L' : 'M'}${x(i).toFixed(1)} ${y(v).toFixed(1)}`
    open = true
  })
  return d
}
