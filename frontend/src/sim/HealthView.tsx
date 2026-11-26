import { useState } from 'react'
import { dataOf } from '../api/client'
import { NotConnected, OriginChip, Sheet, SourceBadge } from '../design/components'
import { Section } from '../views/shared'
import '../views/views.css'
import { AdviceList } from './advice'
import { BASIS_TEXT, POLL_LOG_MS, chanceText, daysText, hoursText, simClock, simValue, useSim, useSimState } from './client'
import type { SimHealth, SimHealthMachine, SimState } from './client'
import { CommandBar, CommandButton, SimulatorGate, UnitStrip } from './parts'

const CAP = 8760
const TICKS = [0, 2190, 4380, 6570, CAP]
const at = (hours: number) => `${(Math.min(hours, CAP) / CAP) * 100}%`

const VERDICT: Record<string, { label: string; text: string }> = {
  PASSED: { label: 'AI passed', text: 'On unseen simulated lives it beat both baselines and its range held, also with wear rates outside the training range.' },
  PASSED_INSIDE_RANGE: { label: 'AI passed inside the training range only', text: 'On unseen simulated lives it beat both baselines and its range held. With wear rates outside the training range it did not pass: see ‘other wear range’.' },
  FAILED: { label: 'Hours baseline', text: 'The AI did not pass its declared test for this machine, so the estimate comes from the machine hours alone.' },
}

const remainingText = (m: SimHealthMachine): string | null => {
  const r = m.estimate?.remaining
  if (!r) return null
  return r.middle >= CAP ? `over ${hoursText(CAP)}` : hoursText(r.middle)
}

function RangeBar({ machine }: { machine: SimHealthMachine }) {
  const r = machine.estimate?.remaining
  if (!r) return <span className="sim-life" />
  const text = `80 % range ${hoursText(r.low)} to ${r.at_cap ? `over ${hoursText(CAP)}` : hoursText(r.high)}`
  return (
    <span className="sim-life" role="img" aria-label={text} title={text}>
      <i style={{ left: at(r.low), right: `calc(100% - ${at(r.high)})` }} />
      <b style={{ left: at(r.middle) }} />
    </span>
  )
}

function MachineTable({ health, selected, onSelect }: { health: SimHealth; selected: string; onSelect: (id: string) => void }) {
  return (
    <div className="vw-scroll" tabIndex={0} role="region" aria-label="Machines">
      <table className="vw-table sim-table sim-health">
        <thead>
          <tr>
            <th scope="col" className="t-heading-md">Machine</th>
            <th scope="col" className="t-heading-md">State</th>
            <th scope="col" className="t-heading-md vw-num">In service</th>
            <th scope="col" className="t-heading-md vw-num">Time left</th>
            <th scope="col" className="t-heading-md sim-life-head">
              80 % range, running hours
              <span className="sim-life-ticks t-caption" aria-hidden="true">{TICKS.map((h) => <span key={h} style={{ left: at(h) }}>{h}</span>)}</span>
            </th>
            <th scope="col" className="t-heading-md vw-num">Outage in 7 d</th>
            <th scope="col" className="t-heading-md vw-num">30 d</th>
            <th scope="col" className="t-heading-md">Estimate by</th>
          </tr>
        </thead>
        <tbody>
          {health.machines.map((m) => (
            <tr key={m.id} className={selected === m.id ? 'sim-row--on' : undefined}>
              <th scope="row"><button type="button" className="sim-rowbutton t-heading-md" aria-pressed={selected === m.id} onClick={() => onSelect(m.id)}>{m.title}</button></th>
              <td><span className={`ds-severity ds-severity--l${m.state === 'FAILED' ? 3 : m.state === 'IN SERVICE' ? 1 : 2} t-chip`}>{m.state}</span></td>
              <td className="t-value-md vw-num">{hoursText(m.service_hours)}</td>
              <td className="t-value-md vw-num">{remainingText(m) ?? <span className="t-caption">no estimate</span>}</td>
              <td><RangeBar machine={m} /></td>
              <td className="t-value-md vw-num">{m.estimate ? chanceText(m.estimate.chance['168']) : ''}</td>
              <td className="t-value-md vw-num">{m.estimate ? chanceText(m.estimate.chance['720']) : ''}</td>
              <td className="t-body-sm">{m.estimate ? BASIS_TEXT[m.estimate.basis] : ''}</td>
            </tr>
          ))}
        </tbody>
      </table>
    </div>
  )
}

/** When, on the simulation clock, that many running hours are over at the present wear and time speed. */
function watchTime(hours: number, health: SimHealth): string {
  const seconds = (hours * 3600) / (health.wear_factor * health.speed)
  const value = seconds < 90 ? `${Math.max(1, Math.round(seconds))} s` : seconds < 5400 ? `${Math.round(seconds / 60)} min` : seconds < 172_800 ? `${Math.round(seconds / 3600)} h` : `${Math.round(seconds / 86_400)} days`
  return `about ${value} of watching at ${health.speed}x time and ${health.wear_factor}x wear`
}

function windowText(m: SimHealthMachine): string {
  const r = m.estimate?.remaining
  if (!r) return 'no estimate'
  if (r.low >= CAP) return `later than ${daysText(CAP)} of running`
  return r.at_cap ? `from ${daysText(r.low)} of running, with no end inside ${daysText(CAP)}` : `between ${daysText(r.low)} and ${daysText(r.high)} of running`
}

function Detail({ machine: m, health, state }: { machine: SimHealthMachine; health: SimHealth; state: SimState }) {
  const e = m.estimate
  const open = health.advice.find((a) => a.machine === m.id && ['OPEN', 'ACCEPTED', 'REJECTED'].includes(a.status))
  const blocked = m.maintenance_hours_left !== null ? 'Already in maintenance' : state.state === 'OFFLINE' || state.state === 'TRIPPED' ? null : 'Stop the unit first: maintenance is done off the grid'
  const verdict = m.verdict ? VERDICT[m.verdict] : null
  return (
    <div className="sim-detail">
      <div>
        <dl className="sim-facts">
          <div><dt className="t-body-sm">Wearing part</dt><dd className="t-body-md">{m.part}</dd></div>
          <div><dt className="t-body-sm">Hours in service, starts</dt><dd className="t-value-md">{hoursText(m.service_hours)}, {m.starts} {m.starts === 1 ? 'start' : 'starts'}</dd></div>
          <div>
            <dt className="t-body-sm">Remaining service time</dt>
            <dd className="t-value-md">{e ? <>{remainingText(m)} <span className="t-body-sm">(80 % range {hoursText(e.remaining.low)} to {e.remaining.at_cap ? `over ${hoursText(CAP)}` : hoursText(e.remaining.high)})</span></> : <NotConnected compact reason={m.state === 'IN SERVICE' ? 'not read yet' : m.state.toLowerCase()} />}</dd>
          </div>
          <div><dt className="t-body-sm">Expected outage window</dt><dd className="t-body-md">{windowText(m)}{e && e.remaining.low < CAP ? <small className="t-caption">Middle estimate: {watchTime(e.remaining.middle, health)}</small> : null}</dd></div>
          <div><dt className="t-body-sm">Outage chance</dt><dd className="t-value-md">{e ? `${chanceText(e.chance['168'])} in 7 days, ${chanceText(e.chance['720'])} in 30 days` : <NotConnected compact reason="no estimate" />}</dd></div>
          <div><dt className="t-body-sm">Length of the repair</dt><dd className="t-value-md">{m.repair_hours} h <span className="t-body-sm">(an assumption)</span></dd></div>
        </dl>
        <h4 className="t-heading-md">Proposed action</h4>
        <p className="t-body-md">{open ? `${open.text}. ${open.status === 'OPEN' ? 'Not answered yet.' : `${open.status === 'ACCEPTED' ? 'Accepted' : 'Rejected'} by ${open.decided_by}.`}` : e ? 'Keep running. No maintenance is proposed.' : 'None: there is no estimate.'}</p>
        <div className="sim-buttons">
          {open?.status === 'OPEN' ? (
            <>
              <CommandButton label="Accept" kind="main" name={`Accept the proposal for the ${m.title}`} action="advice" args={{ advice: open.id, decision: 'accept' }} />
              <CommandButton label="Reject" name={`Reject the proposal for the ${m.title}`} action="advice" args={{ advice: open.id, decision: 'reject' }} />
            </>
          ) : null}
          <CommandButton label="Do maintenance" name={`Do maintenance: ${m.title}`} action="maintenance" args={{ machine: m.id }} blocked={blocked} />
        </div>
        <p className="t-caption ds-muted">
          {m.maintenance_hours_left !== null ? `In maintenance, ${m.maintenance_hours_left} h left on the wear clock. The machine then returns as new.` : `${blocked ?? 'The unit is off the grid'}. It takes the machine out for ${m.repair_hours} h on the wear clock and returns it as new.`}
        </p>
      </div>
      <div>
        <h4 className="t-heading-md">Main reasons</h4>
        {!e ? (
          <p className="t-body-md vw-note">There is no estimate to explain.</p>
        ) : e.basis === 'HOURS' ? (
          <p className="t-body-md vw-note">The estimate uses {hoursText(m.service_hours)} in service and nothing else.</p>
        ) : e.reasons.length === 0 ? (
          <p className="t-body-md vw-note">None of the machine’s own readings shortens the estimate by 50 h or more on its own.</p>
        ) : (
          <table className="vw-table">
            <thead>
              <tr><th scope="col" className="t-heading-md">Reading</th><th scope="col" className="t-heading-md vw-num">Now</th><th scope="col" className="t-heading-md vw-num">Usual at this load</th><th scope="col" className="t-heading-md vw-num">Effect</th></tr>
            </thead>
            <tbody>
              {e.reasons.map((r) => (
                <tr key={r.tag}>
                  <th scope="row" className="t-body-md">{r.title}</th>
                  <td className="t-value-md vw-num">{simValue(r.value, r.unit)} {r.unit}</td>
                  <td className="t-value-md vw-num">{simValue(r.usual, r.unit)} {r.unit}</td>
                  <td className="t-value-md vw-num">−{hoursText(r.hours)}</td>
                </tr>
              ))}
            </tbody>
          </table>
        )}
        <p className="t-caption ds-muted">{health.limits.reasons}</p>
        <h4 className="t-heading-md">How far to trust it</h4>
        {verdict ? <p className="t-body-md"><strong>{verdict.label}.</strong> {verdict.text}</p> : <NotConnected reason="no test result" />}
        {m.test ? (
          <div className="vw-scroll" tabIndex={0} role="region" aria-label="Test scores">
          <table className="vw-table">
            <thead>
              <tr><th scope="col" className="t-heading-md">Unseen simulated lives</th><th scope="col" className="t-heading-md vw-num">AI</th><th scope="col" className="t-heading-md vw-num">Hours only</th><th scope="col" className="t-heading-md vw-num">Average life</th></tr>
            </thead>
            <tbody>
              {(['test', 'test_out_of_range'] as const).map((set) => {
                const s = m.test![set].scores
                const name = set === 'test' ? 'Same wear range' : 'Other wear range'
                return [
                  <tr key={set}><th scope="row" className="t-body-sm">{name}: mean error, h</th>{(['ai', 'hours', 'average_life'] as const).map((k) => <td key={k} className="t-value-sm vw-num">{Math.round(s[k].mae_hours)}</td>)}</tr>,
                  <tr key={`${set}-b`}><th scope="row" className="t-body-sm">{name}: Brier, 30 d</th>{(['ai', 'hours', 'average_life'] as const).map((k) => <td key={k} className="t-value-sm vw-num">{s[k].brier_720.toFixed(4)}</td>)}</tr>,
                  <tr key={`${set}-c`}><th scope="row" className="t-body-sm">{name}: range holds</th>{(['ai', 'hours', 'average_life'] as const).map((k) => <td key={k} className="t-value-sm vw-num">{s[k].range_coverage === undefined ? 'none' : `${(s[k].range_coverage * 100).toFixed(1)} %`}</td>)}</tr>,
                ]
              })}
            </tbody>
          </table>
          </div>
        ) : null}
        <p className="t-caption ds-muted">Lower error and Brier are better; the 80 % range should hold 70 to 90 % of the time. Pass rules were written before training. The rule for the other wear range could be read two ways; the stricter reading was chosen after the results were seen.</p>
      </div>
    </div>
  )
}

export function HealthView() {
  const state = useSimState()
  const resource = useSim<SimHealth>('health', POLL_LOG_MS)
  const health = dataOf(resource)
  const [selected, setSelected] = useState('turbine')
  return (
    <SimulatorGate state={state}>
      {(data) => {
        const machine = health?.machines.find((m) => m.id === selected)
        return (
          <div className="sim-view">
            <Sheet title="Machine Health" meta={<SourceBadge source="sim" />}>
              <UnitStrip data={data} />
              <CommandBar />
            </Sheet>
            <p className="t-body-md vw-note"><strong>Simulated failures only.</strong> {health?.note ?? ''}</p>
            {!health || !machine ? (
              resource.status === 'error' ? <NotConnected reason={`Machine health: ${resource.message}`} /> : <p className="t-caption vw-loading" role="status">Loading machine health…</p>
            ) : (
              <>
                <Section title="Machines" aside={<OriginChip origin="SIMULATED" />}>
                  <p className="t-body-sm sim-read" role="status">
                    {health.missing ? <NotConnected reason={`AI: ${health.missing}.`} /> : (
                      <>
                        <strong className="t-chip">{health.blocked ? 'NOT READING' : 'READING'}</strong>{' '}
                        {health.blocked ? `${health.blocked}. ` : ''}
                        {health.read_at_s === null ? 'No reading yet.' : `Last reading at ${simClock(health.read_at_s)} of the simulation clock${health.blocked ? '; the estimates below are from then' : ''}.`}
                      </>
                    )}
                    {health.faults_active ? ' A fault is injected: stuck valves and drifting sensors were not in the training data.' : ''}
                  </p>
                  <MachineTable health={health} selected={selected} onSelect={setSelected} />
                  <p className="t-caption vw-note">{health.limits.reading} Hours are running hours on the wear clock; estimates stop at {CAP} h.</p>
                </Section>
                <Section title={machine.title} aside={<OriginChip origin="SIMULATED" />}><Detail machine={machine} health={health} state={data} /></Section>
                <Section title="Proposals" aside={<OriginChip origin="SIMULATED" />}>
                  <AdviceList health={health} empty="No proposal since the simulator started." />
                  <p className="t-caption vw-note">{health.limits.proposal}</p>
                </Section>
              </>
            )}
          </div>
        )
      }}
    </SimulatorGate>
  )
}
