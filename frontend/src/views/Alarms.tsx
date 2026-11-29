import { useState } from 'react'
import { POLL_SLOW_MS, dataOf, useResource } from '../api/client'
import type { DecisionHistory, ModelCatalog } from '../api/types'
import { DecisionCard, DecisionRow, DecisionRowHeader, NotConnected, OriginChip, Sheet, SeverityBadge, SourceBadge } from '../design/components'
import { ASKS } from './levels'
import { lineageHref } from '../app/route'
import { FailedRoutes, LevelCount, Section } from './shared'
import { DecisionReview } from './DecisionReview'
import { eventKey, latestLit, toEvent, useArrival } from './decisions'
import './views.css'

type Filter = 'all' | 2 | 3

/** How many log rows are drawn at first. The route may return many; the rest are one press away. */
const PAGE = 50

export function Alarms() {
  const decisions = useResource<DecisionHistory>('/decision/history')
  const models = useResource<ModelCatalog>('/models', POLL_SLOW_MS)
  const [filter, setFilter] = useState<Filter>('all')
  const [limit, setLimit] = useState(PAGE)

  const data = dataOf(decisions)
  const rows = data?.events ?? []
  const lit = latestLit(rows)
  const arrived = useArrival(eventKey(lit))
  const shown = rows.filter((row) => filter === 'all' || row.decision.level === `LEVEL_${filter}`)
  const levels = dataOf(models)?.decision_support?.levels

  return (
    <div className="alm">
      <div className="alm-main">
        <FailedRoutes routes={[['/decision/history', decisions], ['/models', models]]} />
        <Sheet title="Alarms and decision support" meta={<SourceBadge source="layer2" />}>
          <div className="vw-card-row">
            <DecisionCard event={lit} runHref={lineageHref(data?.contract.run_id)} arrived={arrived} unavailable={decisions.status === 'ok' ? null : decisions.status === 'error' ? `decision history: ${decisions.message}` : 'decision history is loading'} actions={lit ? <DecisionReview eventId={lit.id} level={lit.level} /> : undefined} />
            <div className="vw-card-side">
              {data ? <LevelCount rows={rows} /> : null}
            </div>
          </div>

          <Section
            title="Decision log"
            aside={
              <div className="ds-toggle" role="group" aria-label="Level filter">
                {(['all', 2, 3] as const).map((value) => (
                  <button key={value} type="button" aria-pressed={filter === value} className={filter === value ? 'is-on' : ''} onClick={() => { setFilter(value); setLimit(PAGE) }}>
                    {value === 'all' ? 'All levels' : `Level ${value}`}
                  </button>
                ))}
              </div>
            }
          >
            {decisions.status !== 'ok' ? (
              <NotConnected reason={decisions.status === 'error' ? `decision history: ${decisions.message}` : 'decision history is loading'} />
            ) : rows.length === 0 ? (
              <NotConnected reason="no stored decision events yet (Level 1 events are never stored)" />
            ) : shown.length === 0 ? (
              <p className="t-body-md vw-note">No stored event at this level in the latest {rows.length}.</p>
            ) : (
              <>
                <div className="vw-scroll vw-scroll--log" role="table" aria-label="Stored decision events, newest first" tabIndex={0}>
                  <DecisionRowHeader />
                  {shown.slice(0, limit).map((row) => (
                    <DecisionRow key={row.event_id} event={toEvent(row)} />
                  ))}
                </div>
                {shown.length > limit ? (
                  <p className="t-body-sm vw-note">
                    Showing the newest {limit} of {shown.length}. <button type="button" className="vw-more t-chip" onClick={() => setLimit(limit + PAGE)}>Show {Math.min(PAGE, shown.length - limit)} more</button>
                  </p>
                ) : null}
              </>
            )}
          </Section>
        </Sheet>
      </div>

      <aside className="alm-side" aria-label="Levels and actions">
        <section className="vw-panel" aria-label="What each level asks of a person">
          <header>
            <h2 className="t-heading-md">What each level asks</h2>
            <OriginChip origin="CONTEXT" />
          </header>
          {levels === undefined ? (
            <NotConnected reason="level list not received" />
          ) : (
            <ul className="vw-levels">
              {levels.map((name) => {
                const ask = ASKS[name]
                return (
                  <li key={name}>
                    {ask ? <SeverityBadge level={ask.level} /> : <span className="t-chip">{name}</span>}
                    <p className="t-body-sm">{ask?.short ?? 'No description is written for this level.'}</p>
                  </li>
                )
              })}
            </ul>
          )}
        </section>

      </aside>
    </div>
  )
}
