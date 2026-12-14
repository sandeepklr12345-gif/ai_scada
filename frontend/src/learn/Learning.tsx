import { createContext, useContext, useEffect, useLayoutEffect, useRef, useState } from 'react'
import type { ReactNode } from 'react'
import type { EquipmentId } from '../components/plant/equipment'
import { dataOf, POLL_SLOW_MS } from '../api/client'
import { simClock, useSimState, useSim } from '../sim/client'
import type { SimTags } from '../sim/client'
import { answer, suggestions } from './questions'
import { searchTerms, termFor } from './glossary'
import type { Term } from './glossary'
import './learning.css'

type Topic = { equipment?: EquipmentId; glossary?: boolean }
type Request = Topic & { trigger: HTMLElement }
const Open = createContext<((request: Request) => void) | null>(null)

export function LearnButton({ label, equipment, glossary, onOpen }: Topic & { label: string; onOpen?: () => void }) {
  const open = useContext(Open)
  if (!open) return null
  return <button type="button" className="dx-btn" onClick={event => {
    open({ equipment, glossary, trigger: event.currentTarget })
    onOpen?.()
  }}>{label}</button>
}

export function Info({ term }: { term: Term }) {
  const [expanded, setExpanded] = useState(false)
  const trigger = useRef<HTMLButtonElement>(null)
  return <span className="learn-inline" onBlur={event => {
    if (!event.currentTarget.contains(event.relatedTarget)) setExpanded(false)
  }} onKeyDown={event => {
    if (expanded && event.key === 'Escape') {
      event.preventDefault()
      event.stopPropagation()
      setExpanded(false)
      trigger.current?.focus()
    }
  }}>
    <button className="learn-info" ref={trigger} type="button" aria-expanded={expanded} aria-label={'Explain ' + term.title}
      onClick={() => setExpanded(!expanded)}>i</button>
    {expanded && <span className="learn-definition" role="note">{term.definition} {term.example}</span>}
  </span>
}

function Glossary({ ask }: { ask: (id: EquipmentId) => void }) {
  const [filter, setFilter] = useState('')
  const terms = searchTerms(filter)
  return <>
    <label>Find a term<input type="search" className="dx-field" value={filter} onChange={e => setFilter(e.target.value)} /></label>
    <p role="status" className="dx-small">{terms.length ? terms.length + ' matching terms' : 'No terms found. Try MW, meter or turbine.'}</p>
    {terms.map(term => <section key={term.title}>
      <h3 className="dx-h3">{term.title}</h3>
      <p>{term.definition} {term.example}</p>
      {term.equipment && <button type="button" className="dx-link" onClick={() => ask(term.equipment!)}>
        Explore {termFor(term.equipment).title}
      </button>}
    </section>)}
  </>
}

function Questions({ equipment }: Topic) {
  const sample = useSimState()
  const tags = dataOf(useSim<SimTags>('tags', POLL_SLOW_MS))
  const [draft, setDraft] = useState('')
  const [question, setQuestion] = useState(equipment ? suggestions(equipment)[1] : '')
  const [openedAt] = useState(() => Date.now())
  const [expired, expire] = useState<typeof sample | null>(null)
  useLayoutEffect(() => {
    if (sample.status !== 'ok') return
    const remaining = Number(sample.at) + 3500 - Date.now()
    const timer = window.setTimeout(() => expire(sample), Math.max(0, remaining))
    return () => window.clearTimeout(timer)
  }, [sample])
  const data = sample.status === 'ok' && expired !== sample && Number(sample.at) > openedAt - 3500 ? sample.data : null
  const result = question ? answer(question, data, tags?.tags ?? [], equipment) : null
  return <>
    <p className="dx-small">Uses simulator readings and a local equipment guide. Answers update as the plant changes.</p>
    {equipment && <p>{termFor(equipment).definition}</p>}
    <div className="learn-links">{[...suggestions(equipment), ...(equipment === 'StepUpTransformer' ? ['Transformer losses', 'Net export'] : [])].map(q =>
      <button key={q} type="button" className="dx-btn" onClick={() => { setDraft(''); setQuestion(q) }}>{q}</button>)}</div>
    <form onSubmit={e => { e.preventDefault(); if (draft.trim()) setQuestion(draft.trim()) }}>
      <label>Ask about the plant<input className="dx-field" maxLength={160} value={draft} placeholder="What does the turbine do?"
        onChange={e => setDraft(e.target.value)} /></label>
      <button type="submit" className="dx-btn dx-btn--main" disabled={!draft.trim()}>Ask</button>
    </form>
    {result && <section aria-label="Answer">
      <h3 className="dx-h3" role="status">{question}</h3>
      <p>{result.text}</p>
      {result.source === 'Equipment guide' ? <p className="dx-small">Equipment guide</p>
        : data?.running && data.data_mode === 'SIMULATED_PLANT' && (result.link || result.tag) &&
          <p className="dx-small">{result.source ?? 'Simulator'} at {simClock(data.clock_s)}{data.paused && ' (paused)'}
            {result.tag && <> {'\u00b7'} <code>{result.tag}</code></>}</p>}
      {result.tag && <a className="dx-link" href={'#/trends/' + result.tag}>View trend</a>}
      {result.link && <a className="dx-link" href={result.link}>{result.label}</a>}
    </section>}
  </>
}

function Drawer({ request, close }: { request: Request; close: () => void }) {
  const [topic, set] = useState<Topic>(request)
  const [previous, remember] = useState(request)
  if (previous !== request) {
    remember(request)
    set(request)
  }
  const header = useRef<HTMLHeadingElement>(null)
  useEffect(() => { header.current?.focus() }, [topic])
  const title = topic.glossary ? 'Glossary' : topic.equipment ? termFor(topic.equipment).title : 'Ask about the plant'
  return <aside className="learn-panel" aria-label="Plant guide" onKeyDown={e => {
    if (e.key === 'Escape' && !e.defaultPrevented) { e.preventDefault(); close() }
  }}>
    <header><h2 className="dx-h2" ref={header} tabIndex={-1}>{title}</h2>
      <button type="button" className="dx-btn" onClick={close} aria-label="Close guide">{'\u00d7'}</button>
    </header>
    <button type="button" className="dx-link" onClick={() => set({ glossary: !topic.glossary })}>
      {topic.glossary ? 'Ask about the plant' : 'Search glossary'}
    </button>
    {topic.glossary ? <Glossary ask={equipment => set({ equipment })} /> : <Questions key={topic.equipment} equipment={topic.equipment} />}
  </aside>
}

export function Learning({ live, children }: { live: boolean; children: ReactNode }) {
  const [request, show] = useState<Request | null>(null)
  useEffect(() => {
    const dismiss = () => show(null)
    window.addEventListener('hashchange', dismiss)
    return () => window.removeEventListener('hashchange', dismiss)
  }, [])
  return <Open.Provider value={live ? show : null}>
    {children}
    {live && request && <Drawer key={request.equipment ?? (request.glossary ? 'terms' : 'ask')} request={request}
      close={() => {
        show(null)
        const trigger = request.trigger.closest('[hidden]') ? document.querySelector<HTMLElement>('.app-menu') : request.trigger
        if (trigger?.isConnected) trigger.focus()
        else document.querySelector<HTMLElement>('.app-main')?.focus()
      }} />}
  </Open.Provider>
}
