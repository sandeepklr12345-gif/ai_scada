import { useEffect, useRef, useState } from 'react'
import type { ReactNode } from 'react'
import type { Resource } from '../api/client'
import { NotConnected } from '../design/components'
import { localClock } from '../app/format'
import { operatorOk, sendCommand, setOperator, simClock, useCommandDesk } from './client'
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

/** Who is sending commands, and what became of the last one. */
export function CommandBar() {
  const { operator, busy, last } = useCommandDesk()
  const ok = operatorOk(operator)
  return (
    <div className="sim-desk">
      <label className="sim-label">
        <span className="t-chip">Operator</span>
        <input className="ds-field" value={operator} maxLength={40} placeholder="Your name" autoComplete="off" aria-invalid={operator !== '' && !ok} aria-describedby="sim-operator-note" onChange={(event) => setOperator(event.target.value)} />
      </label>
      <p className="sim-desk-last t-body-sm" role="status" aria-live="polite">
        {busy ? 'Sending…' : last ? (
          <><strong className={`sim-result${last.ok ? '' : ' sim-result--no'} t-chip`}>{last.ok ? 'ACCEPTED' : 'NOT CARRIED OUT'}</strong> {last.text} <span className="t-caption ds-muted">{localClock(last.at)}</span></>
        ) : ok ? 'No command sent yet.' : operator === '' ? 'Type a name to enable the controls.' : "A name may have letters, numbers, spaces and . ' - only."}
      </p>
      <small id="sim-operator-note" className="t-caption ds-muted">The name is written to the command log. There is no login.</small>
    </div>
  )
}

/** A button that sends one command. Disabled without an operator name, while a command is on its way, or when `blocked` says why. */
export function CommandButton(props: { label: string; action: string; args?: Record<string, string | number | boolean>; kind?: 'main' | 'danger'; blocked?: string | null; name?: string; onSent?: (accepted: boolean) => void }) {
  const { label, action, args, kind, blocked = null, name, onSent } = props
  const { operator, busy } = useCommandDesk()
  const reason = blocked ?? (operatorOk(operator) ? null : 'Type an operator name first')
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
    const reason = blocked ?? (operatorOk(operator) ? null : 'Type an operator name first')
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
