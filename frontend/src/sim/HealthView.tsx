import { useState } from 'react'
import { dataOf } from '../api/client'
import { ChartFrame, NotConnected, Sheet } from '../design/components'
import { Section } from '../views/shared'
import '../views/views.css'
import { AdviceList } from './advice'
import { AiLayers } from './AiLayers'
import { BASIS_TEXT, POLL_LOG_MS, chanceText, daysText, hoursText, simClock, simValue, useSim, useSimState } from './client'
import type { SimHealth, SimHealthMachine, SimState } from './client'
import { VERDICT } from './notes'
import { CommandButton, LargeDialog, SimulatorGate } from './parts'

const CAP = 8760
const TICKS = [0, 2190, 4380, 6570, CAP]
const at = (hours: number) => `${(Math.min(hours, CAP) / CAP) * 100}%`

const remainingText = (m: SimHealthMachine): string | null => {
  const r = m.estimate?.remaining
  if (!r) return null
  return r.middle >= CAP ? `over ${hoursText(CAP)}` : hoursText(r.middle)
}

const highText = (r: NonNullable<SimHealthMachine['estimate']>['remaining']) => (r.at_cap ? `over ${hoursText(CAP)}` : hoursText(r.high))

/** The small bar in the table. It is a button: clicking it opens every machine's range large. */
function RangeBar({ machine, onOpen }: { machine: SimHealthMachine; onOpen: () => void }) {
  const r = machine.estimate?.remaining
  if (!r) return <span className="sim-life" />
  return (
    <button type="button" className="sim-life-open" onClick={onOpen} aria-label={`80 % range ${hoursText(r.low)} to ${highText(r)}. Enlarge the ranges`} title="Click to enlarge">
      <span className="sim-life">
        <i style={{ left: at(r.low), right: `calc(100% - ${at(r.high)})` }} />
        <b style={{ left: at(r.middle) }} />
      </span>
    </button>
  )
}

const BIG = { w: 1000, label: 230, right: 24, top: 30, row: 40 }
const BIG_TICKS = [0, 1000, 2000, 3000, 4000, 5000, 6000, 7000, 8000, CAP]

/** Every machine's 80 % range on one wide scale, with the numbers under it. The chosen machine is marked. */
function RangesLarge({ health, selected }: { health: SimHealth; selected: string }) {
  const { w: W, label: L, right: R, top: T, row } = BIG
  const H = T + row * health.machines.length + 8
  const x = (hours: number) => L + (Math.min(hours, CAP) / CAP) * (W - L - R)
  return (
    <ChartFrame
      title="Remaining service time, 80 % range"
      unit="running hours"
      connected
      legend={
        <>
          <span><svg width="28" height="10" aria-hidden="true"><rect className="sim-big-range" x="0" y="1" width="28" height="8" rx="4" /></svg>80 % range</span>
          <span><svg width="10" height="12" aria-hidden="true"><line className="sim-big-middle" x1="5" x2="5" y1="0" y2="12" /></svg>Middle estimate</span>
          <span>Scale ends at {hoursText(CAP)}, one year</span>
        </>
      }
    >
      <svg viewBox={`0 0 ${W} ${H}`} role="img" aria-label="Remaining service time of each machine, 80 % range in running hours">
        {BIG_TICKS.map((h) => (
          <g key={h}>
            <line className="fc-grid" x1={x(h)} x2={x(h)} y1={T - 6} y2={H - 8} />
            <text className="fc-tick" x={x(h)} y={T - 12} textAnchor={h === CAP ? 'end' : 'middle'}>{h}</text>
          </g>
        ))}
        {health.machines.map((m, i) => {
          const r = m.estimate?.remaining
          const mid = T + row * i + row / 2
          return (
            <g key={m.id}>
              {m.id === selected ? <rect className="sim-big-on" x={0} y={T + row * i} width={W} height={row} /> : null}
              <text className="sim-big-label" x={L - 16} y={mid} textAnchor="end" dominantBaseline="central">{m.title}</text>
              {r ? (
                <>
                  <rect className="sim-big-range" x={x(r.low)} y={mid - 8} width={Math.max(2, x(r.high) - x(r.low))} height={16} rx={8} />
                  <line className="sim-big-middle" x1={x(r.middle)} x2={x(r.middle)} y1={mid - 13} y2={mid + 13} />
                </>
              ) : (
                <text className="fc-tick" x={L} y={mid} dominantBaseline="central">no estimate ({m.state.toLowerCase()})</text>
              )}
            </g>
          )
        })}
      </svg>
      <table className="vw-table">
        <thead>
          <tr>
            <th scope="col" className="t-heading-md">Machine</th>
            <th scope="col" className="t-heading-md vw-num">Low</th>
            <th scope="col" className="t-heading-md vw-num">Middle</th>
            <th scope="col" className="t-heading-md vw-num">High</th>
            <th scope="col" className="t-heading-md">Estimate by</th>
          </tr>
        </thead>
        <tbody>
          {health.machines.map((m) => {
            const r = m.estimate?.remaining
            return (
              <tr key={m.id} className={m.id === selected ? 'sim-row--on' : undefined}>
                <th scope="row" className="t-body-md">{m.title}</th>
                {r ? (
                  <>
                    <td className="t-value-md vw-num">{hoursText(r.low)}</td>
                    <td className="t-value-md vw-num">{remainingText(m)}</td>
                    <td className="t-value-md vw-num">{highText(r)}</td>
                    <td className="t-body-sm">{m.estimate ? BASIS_TEXT[m.estimate.basis] : ''}</td>
                  </>
                ) : (
                  <td colSpan={4} className="t-caption">no estimate ({m.state.toLowerCase()})</td>
                )}
              </tr>
            )
          })}
        </tbody>
      </table>
    </ChartFrame>
  )
}

function MachineTable({ health, selected, onSelect }: { health: SimHealth; selected: string; onSelect: (id: string) => void }) {
  const [large, setLarge] = useState(false)
  return (
    <div className="vw-scroll" tabIndex={0} role="region" aria-label="Machines">
      <LargeDialog title="Remaining service time" open={large} onClose={() => setLarge(false)}>{() => <RangesLarge health={health} selected={selected} />}</LargeDialog>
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
              <td><RangeBar machine={m} onOpen={() => { onSelect(m.id); setLarge(true) }} /></td>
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
          <div><dt className="t-body-sm">Length of the repair</dt><dd className="t-value-md">{m.repair_hours} h</dd></div>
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
        {m.maintenance_hours_left !== null ? <p className="t-caption ds-muted">In maintenance, {m.maintenance_hours_left} h left.</p> : null}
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
        <h4 className="t-heading-md">How far to trust it</h4>
        {verdict ? <p className="t-body-md"><strong>{verdict.label}</strong> on unseen simulated lives. <a className="vw-link t-body-sm" href="#/sim-details">Scores</a></p> : <NotConnected reason="no test result" />}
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
            <Sheet title="Machine health" meta="AI layers 2 and 3. Simulated failures only." />
            <Section title="AI layers"><AiLayers here="health" /></Section>
            {!health || !machine ? (
              resource.status === 'error' ? <NotConnected reason={`Machine health: ${resource.message}`} /> : <p className="t-caption vw-loading" role="status">Loading machine health…</p>
            ) : (
              <>
                <Section title="Machines">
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
                </Section>
                <Section title={machine.title}><Detail machine={machine} health={health} state={data} /></Section>
                <Section title="Proposals">
                  <AdviceList health={health} empty="No proposal since the simulator started." />
                </Section>
              </>
            )}
          </div>
        )
      }}
    </SimulatorGate>
  )
}
