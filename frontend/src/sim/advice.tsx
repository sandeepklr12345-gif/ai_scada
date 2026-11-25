import { NotConnected } from '../design/components'
import { BASIS_TEXT, chanceText, simClock } from './client'
import type { SimAdvice, SimHealth } from './client'
import { CommandButton } from './parts'

const STATUS_LEVEL: Record<SimAdvice['level'], 2 | 3> = { SOON: 2, NOW: 3 }

/** Accept and Reject write the answer to the log. Neither sends anything to the plant. */
export function AdviceList({ health, limit, empty }: { health: SimHealth; limit?: number; empty: string }) {
  if (health.missing) return <NotConnected reason={`AI advice: ${health.missing}.`} />
  const rows = limit ? health.advice.slice(0, limit) : health.advice
  return (
    <>
      {rows.length === 0 ? (
        <p className="t-body-md vw-note">{empty}</p>
      ) : (
        <ol className="sim-advice" aria-label="AI proposals, newest first">
          {rows.map((advice) => (
            <li key={advice.id}>
              <header>
                <span className={`ds-severity ds-severity--l${advice.status === 'OPEN' ? STATUS_LEVEL[advice.level] : 1} t-chip`}>{advice.level === 'NOW' ? 'WITHIN 7 DAYS' : 'WITHIN 30 DAYS'}</span>
                <strong className="t-heading-md">{advice.title}</strong>
                <span className="t-chip">{advice.status}</span>
                <span className="t-caption ds-muted">No. {advice.id}, raised at {simClock(advice.raised_s)}, {BASIS_TEXT[advice.basis]}</span>
              </header>
              <p className="t-body-md">{advice.text}.</p>
              <p className="t-body-sm ds-muted">
                When raised: outage within 7 days {chanceText(advice.chance['168'])}, within 30 days {chanceText(advice.chance['720'])}.
                {advice.reasons.length > 0 ? ` Main reason: ${advice.reasons[0].title.toLowerCase()} ${advice.reasons[0].value} ${advice.reasons[0].unit}, usually ${advice.reasons[0].usual}.` : ''}
              </p>
              {advice.status === 'OPEN' ? (
                <div className="sim-buttons">
                  <CommandButton label="Accept" kind="main" name={`Accept proposal ${advice.id}`} action="advice" args={{ advice: advice.id, decision: 'accept' }} />
                  <CommandButton label="Reject" name={`Reject proposal ${advice.id}`} action="advice" args={{ advice: advice.id, decision: 'reject' }} />
                </div>
              ) : (
                <p className="t-caption ds-muted">
                  {advice.decided_by ? `Answered by ${advice.decided_by} at ${simClock(advice.decided_s) ?? ''}. ` : ''}
                  {advice.closed ? `Ended: ${advice.closed}.` : ''}
                </p>
              )}
            </li>
          ))}
        </ol>
      )}
      <p className="t-caption vw-note">The AI proposes and the operator decides. An answer is written to the log and changes nothing in the plant: stop the unit and start the maintenance yourself.</p>
    </>
  )
}
