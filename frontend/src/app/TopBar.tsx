import { LearnButton } from '../learn/Learning'
import { useEffect, useRef, useState } from 'react'
import type { ReactNode } from 'react'
import { SoundControls } from '../sim/AlarmSound'
import { applyTheme, initialTheme } from '../design/theme'
import { hrefOf, lessonPages, researchPages, simulationPages, sourceOf } from './route'
import type { ViewId } from './route'
import { readLayout, saveLayout } from './layout'

const pages = {
  Overview: 'M3 3h7v7H3z M14 3h7v7h-7z M3 14h7v7H3z M14 14h7v7h-7z',
  Explore: 'M12 2 2 7v10l10 5 10-5V7z M2 7l10 5 10-5M12 12v10',
  Monitoring: 'M2 12h5l3-9 4 18 3-9h5',
  Alarms: 'M4 17h16l-2-4V9a6 6 0 0 0-12 0v4zM10 20q2 3 4 0',
  'AI Insights': 'M3 19V9m6 10V5m6 14v-7m6 7V3',
  'Simulation Lab': 'M8 3h8M10 3v7L4 19q-1 2 2 2h12q3 0 2-2l-6-9V3M7 15h10',
  Controls: 'M3 6h7m4 0h7M3 17h3m4 0h11M10 3h4v6h-4zM6 14h4v6H6z',
  'More tools': 'M3 12h2m6 0h2m6 0h2',
}
const labels = { ...simulationPages, ...researchPages, ...lessonPages, home: 'Overview', 'sim-details': 'Plant details' }
const research = Object.keys(researchPages) as ViewId[]
const desktop = '(min-width: 1280px) and (min-height: 641px)'

const isWide = () => window.matchMedia?.(desktop).matches ?? false

function Icon({ name }: { name: keyof typeof pages }) {
  return <svg viewBox="0 0 24 24" aria-hidden="true"><path d={pages[name]} /></svg>
}

type Props = { view: ViewId; skipLabel: string; onSkip: () => void; status?: ReactNode }

export function TopBar({ view, skipLabel, onSkip, status }: Props) {
  const [theme, setTheme] = useState(initialTheme)
  const [layout, setLayout] = useState(readLayout)
  const [wide, setWide] = useState(isWide)
  const [drawer, setDrawer] = useState(false)
  const trigger = useRef<HTMLButtonElement>(null)
  const nav = useRef<HTMLElement>(null)
  const visible = wide ? !layout.collapsed : drawer
  const operator = layout.mode === 'Operator'
  const replay = sourceOf(view) === 'replay'
  const lesson = sourceOf(view) === 'lesson'

  useEffect(() => { saveLayout(layout); window.dispatchEvent(new CustomEvent("plant-layout", { detail: layout.mode })) }, [layout])
  useEffect(() => {
    const media = window.matchMedia?.(desktop)
    const close = () => setDrawer(false)
    const resize = () => {
      if (nav.current?.contains(document.activeElement)) trigger.current?.focus()
      setWide(media?.matches ?? false)
      close()
    }
    media?.addEventListener('change', resize)
    window.addEventListener('hashchange', close)
    return () => {
      media?.removeEventListener('change', resize)
      window.removeEventListener('hashchange', close)
    }
  }, [])
  useEffect(() => {
    if (!wide && drawer) nav.current?.querySelector<HTMLElement>('a')?.focus()
  }, [wide, drawer])
  useEffect(() => {
    if (!drawer || wide) return
    const dismiss = (event: KeyboardEvent) => {
      if (event.key === 'Escape' && !event.defaultPrevented) {
        setDrawer(false)
        trigger.current?.focus()
      }
    }
    document.addEventListener('keydown', dismiss)
    return () => document.removeEventListener('keydown', dismiss)
  }, [drawer, wide])

  function link(id: ViewId, icon?: keyof typeof pages, name: string = labels[id]) {
    return <a key={id} href={hrefOf(id)} aria-current={view === id ? 'page' : undefined}
      onClick={event => {
        if (event.ctrlKey || event.metaKey || event.shiftKey || event.altKey) return
        setDrawer(false)
        if (view === id) onSkip()
      }}>
      {icon && <Icon name={icon} />}{name}
    </a>
  }
  function group(name: keyof typeof pages, ids: ViewId[]) {
    return <details key={name} open={ids.includes(view)}>
      <summary><Icon name={name} />{name}</summary>
      <div>{ids.map(id => link(id))}
        {name === 'AI Insights' && !replay && <LearnButton label="Ask the plant" onOpen={() => setDrawer(false)} />}
      </div>
    </details>
  }

  return <>
    <header className="dx-top" data-mode={layout.mode}>
      <a className="dx-skip" href={hrefOf(view)} onClick={e => { e.preventDefault(); setDrawer(false); onSkip() }}>{skipLabel}</a>
      <button className="dx-btn app-menu" ref={trigger} aria-expanded={visible} aria-controls="workspace-pages"
        onClick={() => wide ? setLayout({ ...layout, collapsed: visible }) : setDrawer(!drawer)}>
        <svg aria-hidden="true" viewBox="0 0 24 24"><path d="M4 6h16M4 12h16M4 18h16" /></svg>Menu
      </button>
      <a className="dx-brand" href="#/home" onClick={() => setDrawer(false)}>AI-SCADA</a>
      <span className="dx-notice">{lesson ? 'Recorded simulation' : replay ? 'Research replay (live monitoring off)' : 'Simulated plant'}</span>
      <span id="mode-description" className="dx-sr">Changes the layout only. Simulator commands still require an authorised sign-in.</span>
      <div className="dx-toggle" role="group" aria-label="Workspace mode" aria-describedby="mode-description">
        {(['Explorer', 'Operator'] as const).map(mode =>
          <button key={mode} aria-pressed={layout.mode === mode} onClick={() => setLayout({ ...layout, mode })}>{mode}</button>)}
      </div>
      <SoundControls />
      <button className="dx-btn" onClick={() => {
        const next = theme === 'dark' ? 'light' : 'dark'
        applyTheme(next)
        setTheme(next)
      }}>{theme === 'dark' ? 'Light theme' : 'Dark theme'}</button>
    </header>
    <div className="app-status">{status}</div>
    <nav className="app-pages" id="workspace-pages" aria-label="Pages" ref={nav} hidden={!visible}
      onBlur={event => {
        if (!wide && event.relatedTarget && event.relatedTarget !== trigger.current && !event.currentTarget.contains(event.relatedTarget)) setDrawer(false)
      }}>
      {link('home', 'Overview')}
      {group('Explore', ['plant', 'grid'])}
      {link('trends', 'Monitoring', 'Monitoring')}
      {link('sim-alarms', 'Alarms')}
      {operator && link('controls', 'Controls')}
      {group('AI Insights', ['sim-forecast', 'health', 'sim-checks'])}
      <details open={view === 'practice' || view === 'faults'}>
        <summary><Icon name="Simulation Lab" />Simulation Lab</summary>
        <div>
          {link('practice')}
          {!lesson && !replay && <p className="dx-small">Practice pauses live monitoring in this tab.</p>}
          {link('faults', undefined, 'Instructor faults')}
        </div>
      </details>
      <details open={replay || view === 'demo' || view === 'sim-details' || (!operator && view === 'controls')}>
        <summary><Icon name="More tools" />More tools</summary>
        <div>
          {!operator && link('controls')}
          {link('demo')}
          {!lesson && !replay && <p className="dx-small">Demo pauses live monitoring in this tab.</p>}
          {link('sim-details')}
          {!replay && <div className="learn-links"><LearnButton label="Glossary" glossary onOpen={() => setDrawer(false)} /></div>}
          <details open={replay}>
            <summary>Research</summary>
            <div>{research.map(id => link(id))}</div>
          </details>
        </div>
      </details>
    </nav>
  </>
}
