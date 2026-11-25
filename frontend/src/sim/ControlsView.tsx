import { useState } from 'react'
import type { CSSProperties, FormEvent } from 'react'
import { POLL_SLOW_MS, dataOf } from '../api/client'
import { OriginChip, Sheet, SourceBadge } from '../design/components'
import { Section } from '../views/shared'
import '../views/views.css'
import { operatorOk, sendCommand, simValue, useCommandDesk, useSim, useSimState } from './client'
import type { SimLimits, SimLoop, SimState } from './client'
import { CommandBar, CommandButton, EmergencyStop, SimulatorGate, UnitStrip } from './parts'

const STEP: Record<string, [number, number]> = { load: [5, 20], pressure: [0.1, 0.5], temperature: [1, 5], level: [5, 20], oxygen: [0.1, 0.5], vacuum: [0.1, 0.5] }
const SEQUENCE_LOOPS = new Set(['load', 'pressure', 'temperature'])
const CURVES = new Set(['pressure', 'oxygen'])
const NO_NAME = 'Type an operator name first'

const clamp = (value: number, low: number, high: number) => Math.min(high, Math.max(low, value))
const at = (fraction: number) => ({ '--at': `${clamp(fraction, 0, 1) * 100}%` }) as CSSProperties

/** A number the operator types, with step buttons that move from the value the simulator reports. */
function Entry(props: { label: string; unit: string; current: number; low: number; high: number; steps: [number, number]; blocked: string | null; action: string; args: Record<string, string> }) {
  const { label, unit, current, low, high, steps, blocked, action, args } = props
  const { operator, busy } = useCommandDesk()
  const [draft, setDraft] = useState('')
  const reason = blocked ?? (operatorOk(operator) ? null : NO_NAME)
  const value = Number(draft.replace(',', '.'))
  const valid = draft.trim() !== '' && Number.isFinite(value) && value >= low && value <= high
  const send = (to: number) => sendCommand(action, { ...args, value: Number(to.toFixed(3)) })
  const submit = (event: FormEvent) => {
    event.preventDefault()
    if (!valid || reason !== null) return
    void send(value).then((accepted) => {
      if (accepted) setDraft('')
    })
  }
  return (
    <form className="sim-entry" onSubmit={submit}>
      {[-steps[1], -steps[0], steps[0], steps[1]].map((step) => (
        <button key={step} type="button" className="ds-button sim-step" disabled={reason !== null || busy} title={reason ?? undefined} aria-label={`${label} ${step > 0 ? 'up' : 'down'} ${Math.abs(step)} ${unit}`} onClick={() => void send(clamp(current + step, low, high))}>
          {step > 0 ? `+${step}` : `−${-step}`}
        </button>
      ))}
      <input className="ds-field" inputMode="decimal" aria-label={`${label}, ${low} to ${high} ${unit}`} aria-invalid={draft !== '' && !valid} placeholder={`${low} to ${high}`} value={draft} disabled={reason !== null} onChange={(event) => setDraft(event.target.value)} />
      <button type="submit" className="ds-button" disabled={reason !== null || busy || !valid}>Set</button>
    </form>
  )
}

function ModeButton({ loop, mode, blocked }: { loop: SimLoop; mode: 'AUTO' | 'MANUAL'; blocked: string | null }) {
  const { operator, busy } = useCommandDesk()
  const on = loop.mode === mode
  const reason = blocked ?? (operatorOk(operator) ? null : NO_NAME)
  return (
    <button
      type="button"
      aria-pressed={on}
      className={on ? 'is-on' : ''}
      disabled={!on && (reason !== null || busy)}
      title={reason ?? undefined}
      onClick={() => {
        if (!on) void sendCommand('mode', { loop: loop.id, mode })
      }}
    >
      {mode}
    </button>
  )
}

function Faceplate({ loop, data, target }: { loop: SimLoop; data: SimState; target: number | null }) {
  const span = loop.setpoint_max - loop.setpoint_min
  const manual = loop.mode === 'MANUAL'
  const sequence = SEQUENCE_LOOPS.has(loop.id) && data.state !== 'RUNNING' ? `The sequence holds this loop while the unit is ${data.state}` : null
  const setpointNote = loop.setpoint_source === 'CURVE' ? 'from the load curve' : target !== null && Math.abs(target - loop.setpoint) > 0.5 ? `ramping, now ${simValue(target, loop.unit)}` : 'set by the operator'
  return (
    <article className="sim-face" aria-label={`${loop.title} controller`}>
      <header>
        <h3 className="t-heading-md">{loop.title}</h3>
        <div className="ds-toggle" role="group" aria-label={`${loop.title} mode`}>
          <ModeButton loop={loop} mode="AUTO" blocked={sequence} />
          <ModeButton loop={loop} mode="MANUAL" blocked={sequence} />
        </div>
      </header>
      <dl className="sim-face-values">
        <div>
          <dt className="t-chip">Value</dt>
          <dd><span className="t-readout">{simValue(loop.measured, loop.unit)}</span> <span className="t-caption">{loop.unit}</span></dd>
        </div>
        <div>
          <dt className="t-chip">Setpoint</dt>
          <dd><span className="t-value-lg">{simValue(loop.setpoint, loop.unit)}</span> <span className="t-caption">{loop.unit}</span></dd>
          <dd className="t-caption">{setpointNote}</dd>
        </div>
        <div>
          <dt className="t-chip">Output</dt>
          <dd><span className="t-value-lg">{loop.output.toFixed(1)}</span> <span className="t-caption">%</span></dd>
          <dd className="t-caption">{loop.output_name}</dd>
        </div>
      </dl>
      <div className="sim-bar" role="img" aria-label={`Value ${simValue(loop.measured, loop.unit)}, setpoint ${simValue(loop.setpoint, loop.unit)} ${loop.unit}, range ${loop.setpoint_min} to ${loop.setpoint_max}`}>
        <span className="t-caption">{loop.setpoint_min}</span>
        <span className="sim-bar-track"><i style={at((loop.measured - loop.setpoint_min) / span)} /><b style={at((loop.setpoint - loop.setpoint_min) / span)} title="setpoint" /></span>
        <span className="t-caption">{loop.setpoint_max}</span>
      </div>
      <div className="sim-bar sim-bar--output" role="img" aria-label={`${loop.output_name} ${loop.output.toFixed(1)} percent`}>
        <span className="t-caption">0</span>
        <span className="sim-bar-track"><i style={at(loop.output / 100)} /></span>
        <span className="t-caption">100 %</span>
      </div>
      <div className="sim-face-set">
        <span className="t-chip">Setpoint</span>
        <Entry label={`${loop.title} setpoint`} unit={loop.unit} current={loop.setpoint} low={loop.setpoint_min} high={loop.setpoint_max} steps={STEP[loop.id] ?? [1, 5]} blocked={null} action="setpoint" args={{ loop: loop.id }} />
        {CURVES.has(loop.id) ? (
          <CommandButton label="Follow the load curve" action="follow" args={{ loop: loop.id }} blocked={loop.setpoint_source === 'CURVE' ? 'Already following the curve' : null} name={`${loop.title}: follow the load curve`} />
        ) : null}
      </div>
      <div className="sim-face-set">
        <span className="t-chip">{loop.output_name}</span>
        <Entry label={loop.output_name} unit="%" current={loop.output} low={0} high={100} steps={[1, 5]} blocked={sequence ?? (manual ? null : 'Switch to MANUAL to move the valve by hand')} action="output" args={{ loop: loop.id }} />
      </div>
      <p className="sim-face-note t-caption">{sequence ?? (manual ? 'MANUAL: the controller is off, the valve stays where you put it.' : 'AUTO: the controller moves the valve.')}</p>
    </article>
  )
}

function Choices({ label, action, values, current }: { label: string; action: string; values: readonly number[]; current: number }) {
  const { operator, busy } = useCommandDesk()
  const ready = operatorOk(operator)
  return (
    <div className="sim-choice">
      <span className="t-chip">{label}</span>
      <div className="ds-toggle" role="group" aria-label={label}>
        {values.map((value) => (
          <button
            key={value}
            type="button"
            aria-pressed={value === current}
            className={value === current ? 'is-on' : ''}
            disabled={value !== current && (!ready || busy)}
            title={ready ? undefined : NO_NAME}
            onClick={() => {
              if (value !== current) void sendCommand(action, { value })
            }}
          >
            {value}x
          </button>
        ))}
      </div>
    </div>
  )
}

export function ControlsView() {
  const state = useSimState()
  const limits = dataOf(useSim<SimLimits>('limits', POLL_SLOW_MS))
  return (
    <SimulatorGate state={state}>
      {(data) => (
        <div className="sim-view">
          <Sheet title="Controls" meta={<div className="vw-meta"><SourceBadge source="sim" /><span className="t-caption">Controls act on the simulation only.</span></div>}>
            <UnitStrip data={data} />
            <CommandBar />
            <div className="sim-controls">
              <div className="sim-choice">
                <span className="t-chip">Unit</span>
                <div className="sim-buttons">
                  <CommandButton label="Start" action="start" kind="main" blocked={data.state === 'OFFLINE' ? null : `Start works only from OFFLINE (now ${data.state})`} />
                  <CommandButton label={data.state === 'STARTING' ? 'Cancel start' : 'Stop'} action="stop" blocked={data.state === 'RUNNING' || data.state === 'STARTING' ? null : `The unit is ${data.state}`} />
                  <CommandButton label="Reset trip" action="reset_trip" blocked={data.state === 'TRIPPED' ? null : 'There is no trip to reset'} />
                  <EmergencyStop blocked={data.state === 'TRIPPED' || data.state === 'OFFLINE' ? `The unit is already ${data.state}` : null} />
                </div>
              </div>
              <Choices label="Simulation speed" action="speed" values={limits?.speeds ?? [data.speed]} current={data.speed} />
              <Choices label="Wear speed" action="wear_factor" values={limits?.wear_factors ?? [data.wear_factor]} current={data.wear_factor} />
              <div className="sim-choice">
                <span className="t-chip">Time</span>
                <CommandButton label={data.paused ? 'Continue' : 'Pause'} action="pause" args={{ on: !data.paused }} />
              </div>
            </div>
          </Sheet>
          <Section title="Control loops" aside={<OriginChip origin="SIMULATED" />}>
            <div className="sim-faces">
              {data.loops.map((loop) => (
                <Faceplate key={loop.id} loop={loop} data={data} target={loop.id === 'load' && data.breaker_closed ? data.tags.load_target : null} />
              ))}
            </div>
            <p className="t-caption vw-note">
              Trips act at once and shut the fuel and turbine valves. No AI moves a valve: every change on this page comes from the operator, a controller in AUTO, the start and stop sequence, or a trip.
              {limits ? ` Load ramps at ${limits.load_ramp_mw_per_min} MW per minute.` : ''}
            </p>
          </Section>
        </div>
      )}
    </SimulatorGate>
  )
}
