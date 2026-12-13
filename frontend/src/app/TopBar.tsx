import { useState } from 'react'
import { applyTheme } from '../design/theme'
import type { Theme } from '../design/theme'
import { hrefOf, sourceOf } from './route'
import type { ViewId } from './route'

/* The one top bar of every page (frontend/DESIGN.md): brand, pages, the single data notice, and the theme. The stored
   replay views sit together under "Research", where the run ids and model terms live. */

const PAGES: { view: ViewId; label: string }[] = [
  { view: 'home', label: 'Home' },
  { view: 'plant', label: 'Plant' },
  { view: 'grid', label: 'Grid' },
  { view: 'controls', label: 'Controls' },
  { view: 'trends', label: 'Trends' },
  { view: 'sim-forecast', label: 'Forecasts' },
  { view: 'health', label: 'Machine health' },
  { view: 'sim-alarms', label: 'Alarms' },
  { view: 'faults', label: 'Faults' },
  { view: 'sim-checks', label: 'AI checks' },
  { view: 'sim-details', label: 'Details' },
  { view: 'overview', label: 'Research' },
]

export function TopBar({ view, skipLabel, onSkip }: { view: ViewId; skipLabel: string; onSkip: () => void }) {
  const [theme, setTheme] = useState<Theme>(() => (document.documentElement.dataset.theme === 'dark' ? 'dark' : 'light'))
  const replay = sourceOf(view) === 'replay'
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
        {PAGES.map((page) => {
          const on = page.view === 'overview' ? replay : page.view === view
          return <a key={page.view} href={hrefOf(page.view)} aria-current={on ? 'page' : undefined}>{page.label}</a>
        })}
      </nav>
      <p className="dx-notice">{replay ? 'Stored data replay, read-only' : 'Simulated plant, not real data'}</p>
      <button type="button" className="dx-btn" aria-pressed={theme === 'dark'} onClick={flip}>Dark theme</button>
    </header>
  )
}
