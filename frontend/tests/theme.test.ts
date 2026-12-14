// @vitest-environment jsdom
import { afterEach, describe, expect, it, vi } from 'vitest'
import { readFileSync } from 'node:fs'
import { applyTheme, initialTheme } from '../src/design/theme'

afterEach(() => {
  vi.restoreAllMocks()
  localStorage.clear()
  delete document.documentElement.dataset.theme
})

describe('workspace foundations', () => {
  it('defaults to light and keeps the existing saved theme without storing anything else', () => {
    expect(initialTheme()).toBe('light')
    applyTheme('dark')
    expect(initialTheme()).toBe('dark')
    expect(Object.keys(localStorage)).toEqual(['ai-scada-theme'])
    localStorage.setItem('ai-scada-theme', 'unknown')
    expect(initialTheme()).toBe('light')
  })

  it('still switches when browser storage is blocked', () => {
    const blocked = () => { throw new Error('blocked') }
    vi.spyOn(Storage.prototype, 'getItem').mockImplementation(blocked)
    vi.spyOn(Storage.prototype, 'setItem').mockImplementation(blocked)
    expect(initialTheme()).toBe('light')
    applyTheme('dark')
    expect(document.documentElement.dataset.theme).toBe('dark')
  })

  it('zeros every generated motion duration under reduced motion', () => {
    const css = readFileSync('src/design/tokens.css', 'utf8')
    const [normal, reduced] = css.split('@media (prefers-reduced-motion: reduce)')
    const durations = [...normal.matchAll(/(--motion-[a-z-]+): (\d+)ms/g)]
    expect(durations.map(([, , ms]) => Number(ms))).toEqual([120, 200, 380])
    for (const [, key] of durations) expect(reduced).toContain(key + ': 0ms')
  })
})
