import { useState } from 'react'
import type { FormEvent } from 'react'
import { dataOf, POLL_SLOW_MS, unlockResearch, useResource } from '../api/client'

type Session = { passcode_set: boolean }
const NOT_SET = 'No Research passcode is set on this computer yet. Set one in a terminal: python -X utf8 -m scripts.api.research_lock set'

/** Shown instead of a Research page until the passcode is given. The API refuses the data without it, so nothing is
    hidden here that the page could still read. */
export function ResearchLockScreen({ reason }: { reason: string | null }) {
  const [passcode, setPasscode] = useState('')
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState<string | null>(null)
  const session = dataOf(useResource<Session>('/research/session', POLL_SLOW_MS))
  const message = error ?? (session?.passcode_set === false ? NOT_SET : reason)

  const submit = async (event: FormEvent) => {
    event.preventDefault()
    if (passcode === '' || busy) return
    setBusy(true)
    const why = await unlockResearch(passcode)
    setPasscode('')
    setError(why)
    setBusy(false)
  }

  return (
    <section className="rl-lock" aria-labelledby="rl-title">
      <h2 id="rl-title" className="t-heading-md">Research is locked</h2>
      <p className="t-body-sm">
        These pages show the project's confidential research results. Enter the Research passcode to open them in this tab.
        They lock again after 8 hours, when you press Lock, or when the API restarts.
      </p>
      <form className="rl-form" onSubmit={(event) => void submit(event)} aria-label="Unlock Research">
        <label className="sim-label">
          <span className="t-chip">Passcode</span>
          <input
            className="ds-field rl-field"
            type="password"
            value={passcode}
            maxLength={128}
            autoComplete="off"
            autoFocus
            aria-invalid={error !== null}
            aria-describedby={message ? 'rl-message' : undefined}
            onChange={(event) => setPasscode(event.target.value)}
          />
        </label>
        <button type="submit" className="ds-button ds-button--main" disabled={busy || passcode === ''}>{busy ? 'Checking…' : 'Unlock'}</button>
      </form>
      {message ? <p id="rl-message" className="t-body-sm rl-message" role="alert">{message}</p> : null}
      <small className="t-caption ds-muted">The simulated plant pages stay open without the passcode.</small>
    </section>
  )
}
