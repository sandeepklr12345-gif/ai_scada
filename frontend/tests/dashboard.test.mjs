import assert from 'node:assert/strict'
import { test } from 'vitest'
import { hrefOf, parseRoute, lessonPages, researchPages, simulationPages, sourceOf } from '../src/app/route.ts'
import { powerChart } from '../src/home/powerChart.ts'

test('navigation preserves the source and encoded route parameters', () => {
  for (const [pages, source] of [[simulationPages, 'simulation'], [researchPages, 'replay'], [lessonPages, 'lesson']]) {
    for (const view of Object.keys(pages)) {
      const route = parseRoute(hrefOf(view, 'a/b %'))
      assert.deepEqual(route, { view, param: 'a/b %' })
      assert.equal(sourceOf(route.view), source)
    }
  }
})

test('unknown pages and broken bookmarks have safe fallbacks', () => {
  assert.equal(parseRoute('#/constructor').view, 'home')
  assert.deepEqual(parseRoute('#/lineage/%FF'), { view: 'lineage', param: null })
})

test('power history waits for two readings and scales a flat trace', () => {
  assert.equal(powerChart(null), null)
  assert.equal(powerChart({ rows: [{ clock_s: 1, power: 0 }] }), null)
  const chart = powerChart({ rows: [1, 2].map(clock_s => ({ clock_s, power: 0 })) })
  assert.equal(chart.powerPath, 'M0.00,50.00L100.00,50.00')
  assert.equal(chart.targetPath, '')
})

test('target lines restart after missing readings', () => {
  const rows = [null, 350, 360, null, 370].map((load_target, clock_s) => ({ clock_s, power: 350, load_target }))
  const chart = powerChart({ rows })
  assert.equal(chart.targetPath.replace(/[^ML]/g, ''), 'MLM')
  assert.equal(chart.powerPath.replace(/[^ML]/g, ''), 'MLLLL')
})
