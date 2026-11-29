import { useEffect, useRef, useState } from 'react'
import type { FormEvent, ReactNode } from 'react'
import type { Resource } from '../api/client'
import { NotConnected } from '../design/components'
import { localClock } from '../app/format'
import { sendCommand, signIn, signOut, simClock, useCommandDesk, whyNot } from './client'
import type { SimState, UnitState } from './client'
import './sim.css'

/** What every simulation view shows while the simulator gives no answer. Old values are never kept on screen. */
export function SimulatorGate({ state, children }: { state: Resource<SimState>; children: (data: SimState) => ReactNode }) {
  if (state.status === 'ok') return children(state.data)
  return (
    <div className="sim-view">
      {state.status === 'error' ? (
        <>
          <NotConnected reason={`The simulator does not answer (${state.message}).`} />
          <p className="t-body-md vw-note">Start it from the project folder with <code className="t-tag">python -X utf8 -m scripts.simulator.service</code>. This page connects by itself.</p>
        </>
      ) : (
        <p className="t-caption vw-loading" role="status">Connecting to the simulator…</p>
      )}
    </div>
  )
}

const STATE_TEXT: Record<UnitState, string> = {
  RUNNING: 'On the grid',
  STARTING: 'Start sequence',
  STOPPING: 'Normal stop, load going down',
  OFFLINE: 'Off the grid, ready to start',
  TRIPPED: 'Tripped',
}

/** Run state, first-out trip, breaker, alarms and speed: one line under the top bar of every simulation page. */
export function UnitStrip({ data }: { data: SimState }) {
  const tripped = data.state === 'TRIPPED'
  const unacknowledged = data.alarms.filter((alarm) => !alarm.acknowledged).length
  const active = data.alarms.filter((alarm) => alarm.state === 'ACTIVE').length
  return (
    <section className="sim-unit" aria-label="Unit state">
      <p className={`sim-unit-item${tripped ? ' sim-unit-item--trip' : ''}`} role="status">
        <span className="sim-unit-key">Unit</span>
        <strong>{data.state}</strong>
        <span>{data.stage ?? STATE_TEXT[data.state]}</span>
      </p>
      {data.first_out ? (
        <p className="sim-unit-item sim-unit-item--trip">
          <span className="sim-unit-key">First out</span>
          <strong>{data.first_out.text}</strong>
          <span>{data.first_out.value === null ? null : `${data.first_out.value}, limit ${data.first_out.limit}, `}at {simClock(data.first_out.clock_s)}</span>
        </p>
      ) : null}
      <p className="sim-unit-item">
        <span className="sim-unit-key">Breaker</span>
        <strong>{data.breaker_closed ? 'CLOSED' : 'OPEN'}</strong>
      </p>
      <p className="sim-unit-item">
        <span className="sim-unit-key">Alarms</span>
        <strong>{active} active</strong>
        <a className="vw-link" href="#/sim-alarms">{unacknowledged} not acknowledged</a>
      </p>
      <p className="sim-unit-item">
        <span className="sim-unit-key">Speed</span>
        <strong>{data.paused ? 'PAUSED' : `${data.speed}x`}</strong>
        <span>wear {data.wear_factor}x</span>
      </p>
    </section>
  )
}

/** Operator ID and password, checked by the simulator. Used by the command bar and by the replay's decision answers. */
export function SignInForm() {
  const { signIn: state } = useCommandDesk()
  const [id, setId] = useState('')
  const [password, setPassword] = useState('')
  const submit = (event: FormEvent) => {
    event.preventDefault()
    if (id.trim() === '' || password === '') return
    void signIn(id, password).then((ok) => { if (ok) setId('') })
    setPassword('')
  }
  return (
    <form className="sim-signin" onSubmit={submit} aria-label="Operator sign-in">
      <label className="sim-label">
        <span className="t-chip">Operator ID</span>
        <input className="ds-field sim-id" value={id} maxLength={20} autoComplete="username" spellCheck={false} autoCapitalize="characters" aria-invalid={state.error !== null} aria-describedby="sim-operator-note" onChange={(event) => setId(event.target.value)} />
      </label>
      <label className="sim-label">
        <span className="t-chip">Password</span>
        <input className="ds-field sim-id" type="password" value={password} maxLength={128} autoComplete="current-password" aria-invalid={state.error !== null} onChange={(event) => setPassword(event.target.value)} />
      </label>
      <button type="submit" className="ds-button ds-button--main" disabled={state.busy || id.trim() === '' || password === ''}>{state.busy ? 'Checking…' : 'Sign in'}</button>
    </form>
  )
}

/** Name, ID and role of the signed-in operator, with Sign out. */
export function SignedIn() {
  const { operator } = useCommandDesk()
  if (!operator) return null
  return (
    <p className="sim-who t-body-sm">
      <span className="t-chip">Signed in</span>
      <strong>{operator.name}</strong>
      <span className="t-tag">{operator.id}</span>
      <span className="sim-role t-chip">{operator.role}</span>
      <button type="button" className="ds-button" onClick={() => void signOut()}>Sign out</button>
    </p>
  )
}

/** Who is signed in to send commands, and what became of the last one. */
export function CommandBar() {
  const { operator, busy, last, signIn: state } = useCommandDesk()
  return (
    <div className="sim-desk">
      {operator ? <SignedIn /> : <SignInForm />}
      <p className="sim-desk-last t-body-sm" role="status" aria-live="polite">
        {!operator ? (state.error ?? 'Controls are locked until an operator signs in.') : busy ? 'Sending…' : last ? (
          <><strong className={`sim-result${last.ok ? '' : ' sim-result--no'} t-chip`}>{last.ok ? 'ACCEPTED' : 'NOT CARRIED OUT'}</strong> {last.text} <span className="t-caption ds-muted">{localClock(last.at)}</span></>
        ) : 'No command sent yet.'}
      </p>
      <small id="sim-operator-note" className="t-caption ds-muted">Commands are logged under your ID.</small>
    </div>
  )
}

/** A button that sends one command. Disabled until a signed-in role allows the action, while a command is on its way, or when `blocked` says why. */
export function CommandButton(props: { label: string; action: string; args?: Record<string, string | number | boolean>; kind?: 'main' | 'danger'; blocked?: string | null; name?: string; onSent?: (accepted: boolean) => void }) {
  const { label, action, args, kind, blocked = null, name, onSent } = props
  const { operator, busy } = useCommandDesk()
  const reason = blocked ?? whyNot(operator, action)
  return (
    <button
      type="button"
      className={`ds-button${kind ? ` ds-button--${kind}` : ''}`}
      disabled={reason !== null || busy}
      title={reason ?? undefined}
      aria-label={name}
      onClick={() => void sendCommand(action, args).then((accepted) => onSent?.(accepted))}
    >
      {label}
    </button>
  )
}

/** Emergency stop asks once more: it opens the breaker and cuts the fuel at once. */
export function EmergencyStop({ blocked }: { blocked: string | null }) {
  const [asking, setAsking] = useState(false)
  const { operator } = useCommandDesk()
  const stopRef = useRef<HTMLButtonElement>(null)
  const returnFocus = useRef(false)
  useEffect(() => {
    if (!asking && returnFocus.current) { returnFocus.current = false; stopRef.current?.focus() }
  }, [asking])
  const cancel = () => { returnFocus.current = true; setAsking(false) }
  if (!asking || blocked !== null) {
    const reason = blocked ?? whyNot(operator, 'emergency_stop')
    return <button ref={stopRef} type="button" className="ds-button ds-button--danger" disabled={reason !== null} title={reason ?? undefined} onClick={() => setAsking(true)}>Emergency stop…</button>
  }
  return (
    <span className="sim-confirm" role="group" aria-label="Confirm the emergency stop" onKeyDown={(e) => { if (e.key === 'Escape') cancel() }}>
      <span className="t-body-sm">Trip the simulated unit now?</span>
      <CommandButton label="Yes, trip" action="emergency_stop" kind="danger" onSent={() => setAsking(false)} />
      <button type="button" className="ds-button" autoFocus onClick={cancel}>Cancel</button>
    </span>
  )
}

/** A large view over the page. Esc, Close or a click outside closes it; its content is drawn only while open. */
export function LargeDialog({ title, open, onClose, children }: { title: string; open: boolean; onClose: () => void; children: () => ReactNode }) {
  const dialog = useRef<HTMLDialogElement>(null)
  useEffect(() => {
    const d = dialog.current
    if (open && d && !d.open) d.showModal()
    else if (!open && d?.open) d.close()
  }, [open])
  return (
    <dialog
      ref={dialog}
      className="sim-dialog"
      aria-label={`${title}, enlarged`}
      onClose={onClose}
      onClick={(event) => {
        event.stopPropagation()
        if (event.target === dialog.current) dialog.current.close() // a click on the backdrop
      }}
      // Esc belongs to the dialog: the page around it must not take it as its own shortcut
      onKeyDown={(event) => { if (event.key === 'Escape') event.stopPropagation() }}
    >
      {open ? children() : null}
      <form method="dialog" className="sim-dialog-close">
        <button type="submit" className="ds-button ds-button--main" autoFocus>Close</button>
      </form>
    </dialog>
  )
}

/** A chart that stays small where it is and opens large when clicked, or through its Enlarge button. */
export function Enlargeable({ title, small, large }: { title: string; small: ReactNode; large: () => ReactNode }) {
  const [open, setOpen] = useState(false)
  return (
    <div className="sim-enlarge" onClick={() => setOpen(true)}>
      {small}
      <button type="button" className="ds-button sim-enlarge-button" onClick={(event) => { event.stopPropagation(); setOpen(true) }} aria-label={`Enlarge ${title}`}>Enlarge</button>
      <LargeDialog title={title} open={open} onClose={() => setOpen(false)}>{large}</LargeDialog>
    </div>
  )
}
