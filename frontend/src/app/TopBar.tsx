import { useEffect, useRef, useState } from 'react'
import { applyTheme } from '../design/theme'
import type { Theme } from '../design/theme'
import { hrefOf, simulationPages, sourceOf } from './route'
import type { ViewId } from './route'

/* The one top bar of every page (frontend/DESIGN.md): brand, pages, the single data notice, and the theme. The stored
   replay views sit together under "Research", where the run ids and model terms live. */

const shortcuts = new Set<ViewId>(['home', 'plant', 'grid', 'controls', 'sim-alarms'])
const PAGES = [
  ...Object.entries(simulationPages).map(([view, label]) => ({ view: view as ViewId, label })),
  { view: 'overview' as const, label: 'Research' },
]

export function TopBar({ view, skipLabel, onSkip }: { view: ViewId; skipLabel: string; onSkip: () => void }) {
  const [theme, setTheme] = useState<Theme>(() => (document.documentElement.dataset.theme === 'dark' ? 'dark' : 'light'))
  const replay = sourceOf(view) === 'replay'
  const menu = useRef<HTMLDetailsElement>(null)
  useEffect(() => {
    const close = (event: PointerEvent) => {
      if (menu.current && !menu.current.contains(event.target as Node)) menu.current.open = false
    }
    document.addEventListener('pointerdown', close)
    return () => document.removeEventListener('pointerdown', close)
  }, [])
  const active = replay ? 'overview' : view
  const link = (page: typeof PAGES[number]) => (
    <a key={page.view} href={hrefOf(page.view)} aria-current={page.view === active ? 'page' : undefined}
      onClick={() => { if (menu.current) menu.current.open = false }}>{page.label}</a>
  )
  const flip = () => {
    const next: Theme = theme === 'dark' ? 'light' : 'dark'
    applyTheme(next)
    setTheme(next)
  }
  return (
    <header className="dx-top">
      <a className="dx-skip" href={hrefOf(view)} onClick={(e) => { e.preventDefault(); onSkip() }}>{skipLabel}</a>
      <a className="dx-brand" href="#/home">AI-SCADA</a>
      <nav className="dx-nav" aria-label="Pages">
        <div className="dx-shortcuts">
          {PAGES.filter(({ view }) => shortcuts.has(view)).map(link)}
        </div>
        <details ref={menu} className="dx-pages"
          onBlur={(event) => {
            if (!event.currentTarget.contains(event.relatedTarget)) event.currentTarget.open = false
          }}
          onKeyDown={(event) => {
            if (event.key === 'Escape') {
              event.currentTarget.open = false
              event.currentTarget.querySelector('summary')?.focus()
            }
          }}>
          <summary>Pages</summary>
          <div className="dx-menu">
            {PAGES.map(page => (
              <div key={page.view} className={shortcuts.has(page.view) ? 'dx-compact-only' : undefined}>
                {link(page)}
              </div>
            ))}
          </div>
        </details>
      </nav>
      <p className="dx-notice">{replay ? 'Stored data replay, read-only' : 'Simulated plant, not real data'}</p>
      <button type="button" className="dx-btn" aria-pressed={theme === 'dark'} onClick={flip}>Dark theme</button>
    </header>
  )
}
