import { useState } from 'react'
import type { FormEvent } from 'react'
import { apiBase, dataOf, refreshNow, researchHeader, researchRefused, useResource } from '../api/client'
import { localClock } from '../app/format'
import { authHeader, signedOut, useCommandDesk } from '../sim/client'
import { SignInForm, SignedIn } from '../sim/parts'

/* The operator's answer to the stored decision in the card: a record in a local review log (POST /decision/reviews),
   signed in with the same operator account as the simulator. It reaches no plant, controller or model. */

type Answer = 'ACKNOWLEDGE' | 'APPROVE' | 'REJECT' | 'OVERRIDE'
type Review = { event_id: number; answer: Answer; note: string; operator_id: string; operator_name: string; role: string; utc: string }
type Reviews = { reviews: Review[] }

const PATH = '/decision/reviews?limit=200'
const LABEL: Record<Answer, string> = { ACKNOWLEDGE: 'Acknowledge', APPROVE: 'Approve', REJECT: 'Reject', OVERRIDE: 'Override' }
/** The decision engine's rules: level 2 needs an approval, level 3 is the operator's own call and is acknowledged. */
const OPEN: Record<2 | 3, Answer[]> = { 2: ['APPROVE', 'REJECT', 'OVERRIDE'], 3: ['ACKNOWLEDGE', 'OVERRIDE'] }
const NOTE_ID = 'ds-review-note'

export function DecisionReview({ eventId, level }: { eventId: number | undefined; level: 2 | 3 }) {
  const { operator, signIn } = useCommandDesk()
  const reviews = useResource<Reviews>(PATH)
  const [busy, setBusy] = useState(false)
  const [overriding, setOverriding] = useState(false)
  const [note, setNote] = useState('')
  const [message, setMessage] = useState<string | null>(null)
  const done = dataOf(reviews)?.reviews.find((review) => review.event_id === eventId)

  const send = async (answer: Answer) => {
    if (eventId === undefined) return
    setBusy(true)
    setMessage(null)
    try {
      const unlock = researchHeader()
      const response = await fetch(`${apiBase}/decision/reviews`, {
        method: 'POST',
        headers: { 'Content-Type': 'application/json', Accept: 'application/json', ...authHeader(), ...unlock },
        body: JSON.stringify({ event_id: eventId, answer, note: answer === 'OVERRIDE' ? note.trim() : '' }),
      })
      const body = (await response.json().catch(() => ({}))) as { status?: string; detail?: string }
      if (response.status === 401 && body.status === 'locked') researchRefused(unlock['X-Research-Token'] ?? null, body.detail)
      else if (response.status === 401) signedOut(body.detail ?? 'Your sign-in has ended. Sign in again.')
      else if (!response.ok) setMessage(body.detail ?? `Not recorded (HTTP ${response.status}).`)
      else { setOverriding(false); setNote('') }
    } catch {
      setMessage('The API does not answer. Nothing was recorded.')
    } finally {
      setBusy(false)
      refreshNow('/decision/reviews')
    }
  }

  const submitOverride = (event: FormEvent) => {
    event.preventDefault()
    if (note.trim() !== '') void send('OVERRIDE')
  }

  let body
  if (eventId === undefined) body = <small className="t-caption">This event has no id, so it cannot be answered.</small>
  else if (done) {
    body = (
      <p className="t-body-sm" role="status">
        <strong className="t-chip">{done.answer}</strong> by {done.operator_name} ({done.operator_id}) at {localClock(new Date(done.utc))}
        {done.note ? <> · “{done.note}”</> : null}
      </p>
    )
  } else if (reviews.status !== 'ok') {
    body = <small className="t-caption">{reviews.status === 'error' ? `Review log: ${reviews.message}` : 'Reading the review log…'}</small>
  } else if (!operator) {
    body = (
      <>
        <SignInForm />
        <small id="sim-operator-note" className="t-caption">Sign in with your operator account (checked by the simulator) to answer this decision.</small>
        {signIn.error ? <small className="t-caption" role="alert">{signIn.error}</small> : null}
      </>
    )
  } else if (overriding) {
    body = (
      <form className="ds-ann-actions" onSubmit={submitOverride} aria-label="Override with a note">
        <label className="sim-label">
          <span className="t-chip">What was done instead</span>
          <input className="ds-field" value={note} maxLength={300} autoFocus onChange={(event) => setNote(event.target.value)} />
        </label>
        <button type="submit" className="ds-button ds-button--main" disabled={busy || note.trim() === ''}>Record override</button>
        <button type="button" className="ds-button" onClick={() => setOverriding(false)}>Cancel</button>
      </form>
    )
  } else {
    body = (Object.keys(LABEL) as Answer[]).map((answer) => {
      const open = OPEN[level].includes(answer)
      return (
        <button key={answer} type="button" className={`ds-button${answer === 'OVERRIDE' ? '' : ' ds-button--main'}`} disabled={!open || busy}
          title={open ? undefined : `A level ${level} decision is answered with ${OPEN[level].map((a) => LABEL[a]).join(' or ')}.`}
          aria-describedby={NOTE_ID}
          onClick={() => (answer === 'OVERRIDE' ? setOverriding(true) : void send(answer))}>
          {LABEL[answer]}
        </button>
      )
    })
  }

  return (
    <div className="ds-ann-actions">
      {operator && !done ? <SignedIn /> : null}
      {body}
      {message ? <small className="t-caption" role="alert">{message}</small> : null}
      <small id={NOTE_ID} className="t-caption">Recorded in the operator review log under your ID, once per decision. Nothing here can change the plant.</small>
    </div>
  )
}
