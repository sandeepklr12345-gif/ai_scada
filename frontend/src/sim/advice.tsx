import { stateLabel } from '../design/stateLabel'
import { Missing } from '../design/Operator'
import { BASIS_TEXT, chanceText, simClock } from './client'
import type { SimAdvice, SimHealth } from './client'
import { CommandButton } from './parts'

const STATUS_LEVEL: Record<SimAdvice['level'], 2 | 3> = { SOON: 2, NOW: 3 }

/** Accept and Reject write the answer to the log. Neither sends anything to the plant. */
export function AdviceList({ health, limit, empty }: { health: SimHealth; limit?: number; empty: string }) {
  if (health.missing) return <Missing reason={`AI advice: ${health.missing}.`} />
  const rows = limit ? health.advice.slice(0, limit) : health.advice
  return (
    <>
      {rows.length === 0 ? (
        <p className="dx-body vw-note">{empty}</p>
      ) : (
        <ol className="sim-advice" aria-label="AI proposals, newest first">
          {rows.map((advice) => (
            <li key={advice.id}>
              <header>
                <span className={`dx-state dx-state--l${advice.status === 'OPEN' ? STATUS_LEVEL[advice.level] : 1} dx-small`}>{advice.level === 'NOW' ? 'Within 7 days' : 'Within 30 days'}</span>
                <strong className="dx-h3">{advice.title}</strong>
                <span className="dx-small">{stateLabel(advice.status)}</span>
                <span className="dx-small dx-ink3">No. {advice.id}, raised at {simClock(advice.raised_s)}, {BASIS_TEXT[advice.basis]}</span>
              </header>
              <p className="dx-body">{advice.text}.</p>
              <p className="dx-small dx-ink3">
                When raised: outage within 7 days {chanceText(advice.chance['168'])}, within 30 days {chanceText(advice.chance['720'])}.
                {advice.reasons.length > 0 ? ` Main reason: ${advice.reasons[0].title.toLowerCase()} ${advice.reasons[0].value} ${advice.reasons[0].unit}, usually ${advice.reasons[0].usual}.` : ''}
              </p>
              {advice.status === 'OPEN' ? (
                <div className="sim-buttons">
                  <CommandButton label="Accept" kind="main" name={`Accept proposal ${advice.id}`} action="advice" args={{ advice: advice.id, decision: 'accept' }} />
                  <CommandButton label="Reject" name={`Reject proposal ${advice.id}`} action="advice" args={{ advice: advice.id, decision: 'reject' }} />
                </div>
              ) : (
                <p className="dx-small dx-ink3">
                  {advice.decided_by ? `Answered by ${advice.decided_by} at ${simClock(advice.decided_s) ?? ''}. ` : ''}
                  {advice.closed ? `Ended: ${advice.closed}.` : ''}
                </p>
              )}
            </li>
          ))}
        </ol>
      )}
      <p className="dx-small vw-note">The AI proposes; the operator decides.</p>
    </>
  )
}
