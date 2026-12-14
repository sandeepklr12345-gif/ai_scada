// Checks WCAG contrast of the token pairs that are actually used together, in both themes.
// Usage: node scripts/check-contrast.mjs   (exit 1 if any pair misses its target)
import { readFileSync } from 'node:fs'
import { dirname, resolve } from 'node:path'
import { fileURLToPath } from 'node:url'

const root = resolve(dirname(fileURLToPath(import.meta.url)), '..')
const t = JSON.parse(readFileSync(resolve(root, 'design/tokens.json'), 'utf8'))

const hexOf = (ref) => {
  const [group, step] = ref.split('/')
  return t.primitives[group][step]
}
const luminance = (hex) => {
  const [r, g, b] = [1, 3, 5].map((i) => parseInt(hex.slice(i, i + 2), 16) / 255)
  const lin = (c) => (c <= 0.03928 ? c / 12.92 : ((c + 0.055) / 1.055) ** 2.4)
  return 0.2126 * lin(r) + 0.7152 * lin(g) + 0.0722 * lin(b)
}
const ratio = (a, b) => {
  const [hi, lo] = [luminance(a), luminance(b)].sort((x, y) => y - x)
  return (hi + 0.05) / (lo + 0.05)
}

const surfaces = ['surface/page', 'surface/panel', 'surface/raised', 'surface/inset']
const TEXT = 4.5
const GRAPHIC = 3
const pairs = [
  ...['text/primary', 'text/secondary', 'text/muted'].flatMap((fg) => surfaces.map((bg) => [fg, bg, TEXT])),
  ['text/on-strong', 'fill/strong', TEXT],
  ...['accent/text', 'quality/fg', 'severity/l2-fg', 'severity/l3-fg'].flatMap((fg) => surfaces.map((bg) => [fg, bg, TEXT])),
  ['severity/l2-fg', 'severity/l2-bg', TEXT],
  ['severity/l3-fg', 'severity/l3-bg', TEXT],
  ['quality/fg', 'quality/bg', TEXT],
  ...['border/control', 'border/strong', 'severity/l2-border', 'severity/l3-border', 'quality/border'].flatMap((fg) => surfaces.map((bg) => [fg, bg, GRAPHIC])),
  ...['border/focus'].flatMap((fg) => surfaces.map((bg) => [fg, bg, GRAPHIC])),
  ['severity/l2-border', 'severity/l2-bg', GRAPHIC],
  ['severity/l3-border', 'severity/l3-bg', GRAPHIC],
  ['quality/border', 'quality/bg', GRAPHIC],
  ...['series/measured', 'series/forecast', 'series/residual', 'flow/steam', 'flow/feedwater', 'flow/cooling', 'flow/coal'].flatMap((fg) =>
    surfaces.map((bg) => [fg, bg, GRAPHIC]),
  ),
]

let worstText = Infinity
let worstGraphic = Infinity
const failures = []
for (const [idx, theme] of [[0, 'dark'], [1, 'light']]) {
  for (const [fg, bg, target] of pairs) {
    const r = ratio(hexOf(t.color[fg][idx]), hexOf(t.color[bg][idx]))
    if (target === TEXT) worstText = Math.min(worstText, r)
    else worstGraphic = Math.min(worstGraphic, r)
    if (r < target) failures.push(`${theme}: ${fg} on ${bg} = ${r.toFixed(2)} (needs ${target})`)
  }
}

console.log(`${pairs.length * 2} pair checks, both themes. Lowest text ${worstText.toFixed(2)}:1, lowest graphic ${worstGraphic.toFixed(2)}:1.`)
if (failures.length) {
  console.error(failures.join('\n'))
  process.exit(1)
}
console.log('All pairs pass.')
