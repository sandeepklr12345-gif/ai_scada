import { useEffect, useRef, useState } from 'react'
import type { EquipmentId } from '../components/plant/equipment'
import { Plant3D } from '../views/Plant3D'
import { PlantDrawing } from '../views/PlantDrawing'
import { webglAvailable } from '../views/environment'
import { EQUIPMENT, EQUIPMENT_ORDER } from '../views/plantData'
import type { Theme } from './theme'
import './workspacePreview.css'

// Isolated, silent fixtures for visual review. No simulator, session or command client.
const roles: Record<EquipmentId, string> = {
  CoalHandlingSystem: 'Moves fuel from storage towards the mill.',
  CoalMill: 'Grinds the fuel before it reaches the boiler.',
  BoilerSystem: 'Heats water to make high-pressure steam.',
  Chimney: 'Carries exhaust gases away from the boiler.',
  TurbineSystem: 'Steam turns the turbine blades and spins the generator shaft.',
  Generator: 'Turns the spinning shaft’s motion into electrical power.',
  StepUpTransformer: 'Raises voltage so electricity can travel long distances with less loss.',
  CondenserSystem: 'Cools used steam back into water.',
  FeedwaterSystem: 'Returns water to the boiler for the next cycle.',
  FeedwaterPump: 'Pushes water into the high-pressure boiler.',
  CoolingSystem: 'Removes heat from the water used to cool the condenser.',
  ProcessPipes: 'Carry water and steam between machines.',
}
const tap = (caption: string, value: string, unit: string) => ({ caption, value, unit, kind: 'simulated' as const })
const taps = {
  steamPressure: tap('Steam pressure', '16.2', 'MPa'), steamTemperature: tap('Steam temperature', '535', '°C'),
  turbineSpeed: tap('Turbine speed', '3000', 'rpm'), forecast: tap('Load target', '440', 'MW'),
  power: tap('Generator', '440', 'MW'), feedwater: tap('Water flow', '370', 'kg/s'),
  vacuum: tap('Condenser', '8', 'kPa'), waterTemperature: tap('Cooling water', '34', '°C'),
}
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
type Page = keyof typeof pages
const stops = ['Overview', 'Boiler', 'Turbine', 'Generator', 'Transformer', 'Grid delivery', 'AI monitoring']
const subjects: (EquipmentId | null)[] = [null, 'BoilerSystem', 'TurbineSystem', 'Generator', 'StepUpTransformer', null, null]
const notes = ['Follow the path from steam to electricity.', 'Heat turns water into steam.', 'Steam spins the turbine.',
  'The generator makes electricity.', 'Voltage rises for the journey to the grid.',
  'Power travels through lines, a substation and feeders to consumers.', 'Check which readings can still be trusted.']
const samples = ['Running', 'Warning', 'Stale meter', 'Critical', 'Acknowledged'] as const
type Sample = typeof samples[number]

export function WorkspacePreview({ theme, choose }: { theme: Theme; choose: (value: Theme) => void }) {
  const [sample, setSample] = useState<Sample>('Running')
  const [operator, setOperator] = useState(false)
  const [expanded, setExpanded] = useState(false)
  const [rail, setRail] = useState(() => window.innerWidth >= 1024)
  useEffect(() => {
    const wide = matchMedia('(min-width: 1024px)')
    const resetMenu = () => setRail(wide.matches)
    wide.addEventListener('change', resetMenu)
    return () => wide.removeEventListener('change', resetMenu)
  }, [])
  const [view, setView] = useState(() => webglAvailable() ? '3D' : '2D')
  const [page, setPage] = useState<Page>('Overview')
  const [selected, select] = useState<EquipmentId | null>(null)
  const [labels, setLabels] = useState(true)
  const [welcome, setWelcome] = useState(true)
  const [step, setStep] = useState<number | null>(null)
  const [silenced, silence] = useState(false)
  const [muted, mute] = useState(true)
  const [showUnits, explain] = useState(false)
  const closeButton = useRef<HTMLButtonElement>(null)
  const origin = useRef<HTMLElement | null>(null)
  const stale = sample === 'Stale meter'
  const critical = sample === 'Critical' || sample === 'Acknowledged'
  const alarm = critical ? 'Critical · Transformer winding temperature high' : sample === 'Warning'
    ? 'Warning · Transformer cooling reduced' : stale ? 'Export meter stale · Last update 12 s ago' : ''
  const readings = [
    ['Net export', stale ? '—' : '405.3', stale ? 'Meter stale' : 'Power leaving the plant'],
    ['Local demand', '320.0', 'Power requested locally'],
    ['Grid losses', '4.8', 'Modelled network losses'],
    ['Plant state', 'Running', 'Generator connected'],
  ]
  const open = selected !== null || page !== 'Overview'
  const close = () => {
    select(null)
    setPage('Overview')
    requestAnimationFrame(() => {
      if (origin.current?.isConnected) origin.current.focus()
      else document.getElementById('workspace')?.focus()
    })
  }
  function inspect(id: EquipmentId) {
    if (!open) origin.current = document.activeElement as HTMLElement
    if (window.innerWidth < 1024) setRail(false)
    select(id)
    setPage('Overview')
    requestAnimationFrame(() => closeButton.current?.focus())
  }
  function navigate(next: Page) {
    if (!open) origin.current = document.activeElement as HTMLElement
    setPage(next)
    select(null)
    if (window.innerWidth < 1024) setRail(false)
    if (next !== 'Overview') requestAnimationFrame(() => closeButton.current?.focus())
  }
  function tour(i: number) {
    if (window.innerWidth < 1024) setRail(false)
    setWelcome(false)
    setStep(i)
    setPage('Overview')
    select(window.innerWidth < 768 ? null : subjects[i])
  }
  function change(next: Sample) {
    setSample(next)
    silence(false)
  }
  const list = <div className="wp-list">{EQUIPMENT_ORDER.map(id =>
    <button key={id} onClick={() => inspect(id)}>{EQUIPMENT[id].title}<span aria-hidden>→</span></button>)}</div>
  const reason = stale ? 'The export reading is too old. We cannot estimate transformer losses until the meter updates.'
    : critical ? 'The winding temperature crossed the sample limit. Review the trend and cooling state. The cause is unconfirmed.'
    : sample === 'Warning' ? 'Fewer coolers are running than requested. Review the cooling groups.'
    : 'The export meter is updating. The transformer raises voltage before power reaches the grid.'
  return <div className="wp" data-expanded={expanded} onKeyDown={e => {
    if (e.key !== 'Escape') return
    if (open) close()
    else if (expanded) setExpanded(false)
    else if (rail && window.innerWidth < 1024) setRail(false)
  }}>
    <a className="wp-skip" href="#workspace" onClick={e => { e.preventDefault(); document.getElementById('workspace')?.focus() }}>Skip to plant</a>
    <div className="wp-test">
      <span>Design sample · Offline · No sound or commands</span>
      <label>Preview state <select value={sample} onChange={e => change(e.target.value as Sample)}>
        {samples.map(s => <option key={s}>{s}</option>)}
      </select></label>
      <a href="#/design">Gallery</a>
    </div>
    <header className="wp-top">
      {!expanded && <button aria-expanded={rail} onClick={() => setRail(!rail)}>☰ Menu</button>}
      <strong>AI-SCADA</strong><span className="wp-sub">Simulated plant</span>
      <div className="wp-seg" role="group" aria-label="Workspace mode">{['Explorer', 'Operator'].map((m, i) =>
        <button key={m} aria-pressed={operator === !!i} onClick={() => { setOperator(!!i); setLabels(!i); explain(false) }}>{m}</button>)}</div>
      <button onClick={() => mute(!muted)} aria-pressed={!muted}>{muted ? 'Sound off' : 'Sound on'}</button>
      <button onClick={() => choose(theme === 'light' ? 'dark' : 'light')}>{theme === 'light' ? 'Dark theme' : 'Light theme'}</button>
    </header>
    {alarm && <div className={'wp-alarm ' + (critical ? 'wp-critical' : stale ? 'wp-stale' : 'wp-warn')}>
      <strong role="status">{alarm}{sample === 'Acknowledged' && ' · Acknowledged'}</strong>
      {sample === 'Critical' && <button disabled={silenced || muted} onClick={() => silence(true)}>{silenced ? 'Silenced' : 'Silence'}</button>}
      <button onClick={() => inspect('StepUpTransformer')}>Locate fault</button>
      <button onClick={() => navigate('Alarms')}>Investigate</button>
    </div>}
    <div className="wp-body">
      {rail && !expanded && <nav aria-label="Workspace">
        {(Object.keys(pages) as Page[]).filter(n => n !== 'Controls' || operator).map(n =>
          <button key={n} aria-current={page === n ? 'page' : undefined} onClick={() => navigate(n)}>
            <svg viewBox="0 0 24 24" aria-hidden><path d={pages[n]} /></svg>{n}
          </button>)}
        <p>600 MW steam plant<br/>Read-only preview</p>
      </nav>}
      <main id="workspace" tabIndex={-1}>
        <div className="wp-row wp-heading">
          <h1>Plant overview</h1>
          {!operator && <button aria-expanded={showUnits} onClick={() => explain(!showUnits)}>ⓘ What is MW?</button>}
          <button onClick={() => setExpanded(!expanded)}>{expanded ? 'Exit expanded view' : 'Expand plant'}</button>
        </div>
        {showUnits && <p className="wp-note">A megawatt (MW) is one million watts. It measures how much power is being produced or used right now.</p>}
        <dl className="wp-readings">{readings.map(([name, value, note], i) => <div key={name}>
          <dt>{name}</dt><dd>{value}{i < 3 && !(stale && !i) && <small> MW</small>}</dd>
          {(!operator || (!i && stale)) && <dd className="wp-caption">{note}</dd>}
        </div>)}</dl>
        {welcome && !alarm && !expanded && <div className="wp-welcome"><span>See how steam becomes electricity.</span>
          <button className="wp-main" onClick={() => tour(0)}>Start tour</button>
          <button className="wp-close" aria-label="Dismiss welcome" onClick={() => setWelcome(false)}>×</button></div>}
        {step !== null && <div className="wp-welcome"><span><strong>{step + 1}/7 · {stops[step]}</strong>　{notes[step]}</span>
          <button disabled={!step} onClick={() => tour(step - 1)}>Previous</button>
          {step < 6 && <button className="wp-main" onClick={() => tour(step + 1)}>Next</button>}
          <button onClick={() => { setStep(null); close() }}>Exit tour</button></div>}
        <div className="wp-row wp-tools">
          <div className="wp-seg" role="group" aria-label="Plant view">{['3D', '2D', 'List'].map(v => <button key={v} aria-pressed={view === v}
            onClick={() => setView(v)}>{v === '2D' ? 'Drawing' : v}</button>)}</div>
          {view === '3D' && <button aria-pressed={labels} onClick={() => setLabels(!labels)}>{labels ? 'Hide labels' : 'Show labels'}</button>}
          <button onClick={() => inspect('StepUpTransformer')}>Inspect transformer</button>
          {(!welcome || expanded) && step === null && <button onClick={() => tour(0)}>Start tour</button>}
        </div>
        <div className={'wp-stage' + (labels ? '' : ' wp-no-labels')}>
          {view === '3D' ? <Plant3D selection={{ id: selected ?? 'Generator' }} onSelect={s => inspect(s.id)}
            onFail={() => setView('2D')} caption="Illustrative flow" /> :
            view === '2D' ? <PlantDrawing taps={taps} selected={selected} onSelect={inspect} /> : list}
        </div>
      </main>
      {open && <aside aria-label="Inspector">
        <div className="wp-row"><h2>{selected ? EQUIPMENT[selected].title : page}</h2>
          <button className="wp-close" ref={closeButton} aria-label="Close inspector" onClick={close}>×</button></div>
        {selected ? <>
          <p>{roles[selected]}</p>
          {selected === 'StepUpTransformer' && <>
            <dl>{[['Input', '406.6 MW'], ['Export', stale ? 'Meter stale' : '405.3 MW'],
              ['Meter difference', stale ? 'Unavailable' : '1.3 MW'], ['Winding temperature', critical ? '118 °C' : '70 °C']].map(([term, value]) =>
              <div className="wp-pair" key={term}><dt>{term}</dt><dd>{value}</dd></div>)}</dl>
            <p>{reason}</p><button className="wp-main" onClick={() => navigate('AI Insights')}>Why this reading?</button>
          </>}
          {selected === 'Generator' && <p>440 MW · 73.3% of rated output</p>}
          <button onClick={() => navigate('Explore')}>All equipment</button>
        </> : page === 'Explore' ? list : page === 'Alarms' ? <>
          <strong>{alarm || 'No active alarms in this sample'}</strong>
          {alarm && <><p>{reason}</p><button onClick={() => inspect('StepUpTransformer')}>Inspect transformer</button></>}
          {sample === 'Critical' && <button onClick={() => change('Acknowledged')}>Preview acknowledgement</button>}
        </> : page === 'AI Insights' ? <>
          <h3>What changed?</h3><p>{reason}</p><h3>Evidence</h3>
          <p>{stale ? 'Meter age · 12 s. Paired readings withheld.' : critical ? 'Winding · 118 °C. Sample limit · 110 °C.' : sample === 'Warning' ? 'Cooling groups · 1 running of 2 requested.' : 'Export · 405.3 MW. Meter age · 0 s.'}</p>
          <button onClick={() => inspect('StepUpTransformer')}>Inspect transformer</button>
        </> : page === 'Monitoring' ? <>
          <h3>Net export · MW</h3>
          <svg viewBox="0 0 300 130" role="img" aria-label={stale ? 'Export history ends in a gap' : 'Sample export trend'}>
            {[20, 60, 100].map(y => <path key={y} d={'M0 ' + y + 'h300'} stroke="var(--wp-line)" />)}
            <path d={'M0 82L27 57L51 68L76 39L100 45L135 34L160 64L185 56L202 75' + (stale ? '' : 'L230 57L265 64L300 53')} stroke="currentColor" strokeWidth="2" fill="none" />
            <text y="124" fill="currentColor">−10 min</text><text x="300" y="124" textAnchor="end" fill="currentColor">Now</text>
          </svg><p>{stale ? 'Gap shown for missing samples.' : 'Illustrative trend · 405.3 MW now'}</p>
        </> : page === 'Controls' ? <><h3>Generator load</h3><p>AUTO · 440 MW</p><p>Read-only sample. Choosing Operator changes the layout only.</p></>
        : page === 'Simulation Lab' ? <><p>Practice replay catalogue</p>
          <ol>{['Demand ramp', 'Transformer overheating', 'Meter failure', 'Transmission fault', 'Emergency shutdown'].map(s => <li key={s}>{s}</li>)}</ol>
          <button onClick={() => { change('Stale meter'); inspect('StepUpTransformer') }}>Preview meter failure</button>
          <button onClick={() => change('Running')}>Reset sample</button></>
        : <><button onClick={() => navigate('Controls')}>Controls</button><button onClick={() => tour(0)}>Start tour</button>
          <p>Research, audit history and settings remain outside this preview.</p></>}
      </aside>}
    </div>
  </div>
}
