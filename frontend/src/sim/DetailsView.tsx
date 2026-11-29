import type { ReactNode } from 'react'
import { POLL_SLOW_MS, dataOf } from '../api/client'
import { NotConnected, Sheet } from '../design/components'
import { Section } from '../views/shared'
import '../views/views.css'
import { POLL_LOG_MS, useSim } from './client'
import type { SimCommands, SimHealth, SimHealthMachine, SimLimits } from './client'
import { PLANT_NOTE, VERDICT, WATCH } from './notes'

/* The background the simulated-plant pages leave out so they stay short for a demo: model limits, sampling, the AI's
   test scores, alarm and trip limits, and what the AI can know about each fault. Open it only when a question needs it. */

function Notes({ items }: { items: ReactNode[] }) {
  return <ul className="vw-list dt-notes">{items.map((item, i) => <li key={i} className="t-body-sm">{item}</li>)}</ul>
}

function Group({ title, href, children }: { title: string; href: string; children: ReactNode }) {
  return (
    <Section title={title} aside={<a className="vw-link t-body-sm" href={href}>Open the page</a>}>
      {children}
    </Section>
  )
}

function TestScores({ machine: m }: { machine: SimHealthMachine }) {
  if (!m.test) return null
  return (
    <div className="vw-scroll" tabIndex={0} role="region" aria-label={`Test scores, ${m.title}`}>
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
  )
}

export function SimDetailsView() {
  const health = dataOf(useSim<SimHealth>('health', POLL_LOG_MS))
  const limits = dataOf(useSim<SimLimits>('limits', POLL_SLOW_MS))
  const commands = dataOf(useSim<SimCommands>('commands?limit=1', POLL_SLOW_MS))

  return (
    <div className="sim-view dt">
      <Sheet title="Details">
        <p className="t-body-sm vw-note">Background for questions about the simulated plant. Each part matches one page.</p>

        <Group title="Home" href="#/home">
          <Notes items={[
            'A 600 MW coal-fired unit running in software. Visitors can start it, change its load, or break it on purpose from Faults.',
            'An AI follows six machines as they wear and proposes maintenance before one fails. The operator decides; the AI never touches the plant.',
            'Steam pressure: steam leaving the boiler. Steam temperature: steam entering the turbine.',
            'Condenser pressure: lower means more power per tonne of steam. Oxygen in the flue gas: shows whether the coal burns with enough air.',
            '"Held at" is the setpoint of the control loop that holds the reading.',
            'Time left before service is the AI’s middle estimate. The AI was trained and tested on simulated failures only, so it says nothing about a real plant.',
          ]} />
        </Group>

        <Group title="Plant" href="#/plant">
          <Notes items={[PLANT_NOTE, 'The 3D animation follows the simulation. Nothing in it was measured.']} />
        </Group>

        <Group title="Controls" href="#/controls">
          <Notes items={[
            'Controls act on the simulation only.',
            'Trips act at once and shut the fuel and turbine valves.',
            'No AI moves a valve: every change comes from the operator, a controller in AUTO, the start and stop sequence, or a trip.',
            ...(limits ? [`Load ramps at ${limits.load_ramp_mw_per_min} MW per minute.`] : []),
            'MANUAL turns the controller off: the valve stays where the operator puts it. In AUTO the controller moves it.',
            'Load, pressure and temperature loops are held by the sequence while the unit is not RUNNING.',
            'Commands need a signed-in operator account. OPERATOR runs the unit; INSTRUCTOR can also inject faults and change speed, wear and pause.',
            'Five wrong passwords lock an account for 15 minutes. A sign-in lasts one shift (8 h) and ends at sign-out or a simulator restart.',
            'Accounts are added from a terminal on this computer: python -X utf8 -m scripts.simulator.access add ID "Name" operator',
            commands?.operator_note ?? 'Each command is logged under the signed-in operator account that sent it.',
          ]} />
        </Group>

        <Group title="Trends" href="#/trends">
          <Notes items={[
            'Times are simulated time. One sample is kept every 10 simulated seconds, from the simulator\'s own file.',
            'Long windows are thinned to 400 points. Up to four tags at once; a dashed line is the loop setpoint where one exists.',
          ]} />
        </Group>

        <Group title="Machine health" href="#/health">
          {health ? (
            <>
              <Notes items={[
                health.note,
                health.limits.reading,
                'Hours are running hours on the wear clock; estimates stop at 8,760 h.',
                health.limits.reasons,
                health.limits.proposal,
                'Lower error and Brier are better; the 80 % range should hold 70 to 90 % of the time. Pass rules were written before training. The rule for the other wear range could be read two ways; the stricter reading was chosen after the results were seen.',
                'Repair lengths are assumptions. Maintenance is done off the grid and returns the machine as new.',
              ]} />
              {health.machines.map((m) => (
                <div key={m.id}>
                  <h4 className="t-heading-md dt-sub">{m.title}</h4>
                  {m.verdict && VERDICT[m.verdict] ? <p className="t-body-sm"><strong>{VERDICT[m.verdict].label}.</strong> {VERDICT[m.verdict].text}</p> : <p className="t-body-sm">No test result.</p>}
                  <TestScores machine={m} />
                </div>
              ))}
            </>
          ) : <NotConnected reason="machine health not received" />}
        </Group>

        <Group title="Alarms and log" href="#/sim-alarms">
          <Notes items={[
            'An alarm leaves the list when it has cleared and been acknowledged. All limits are assumptions of the simulator.',
            'The AI proposes and the operator decides. An answer is written to the log and changes nothing in the plant: the operator stops the unit and starts the maintenance.',
            'The logs show the newest 200 lines of this run; the simulator\'s file keeps more.',
          ]} />
          {limits ? (
            <div className="vw-scroll" tabIndex={0} role="region" aria-label="Alarm and trip limits">
              <table className="vw-table sim-table">
                <thead><tr>{['Kind', 'Text', 'Tag', 'Limit'].map((t) => <th key={t} scope="col" className="t-heading-md">{t}</th>)}</tr></thead>
                <tbody>
                  {[...limits.trips.map((l) => ({ ...l, kind: 'TRIP' })), ...limits.alarms.map((l) => ({ ...l, kind: 'ALARM' }))].map((l) => (
                    <tr key={`${l.kind}-${l.tag}-${l.op}-${l.limit}`}>
                      <td><span className={`ds-severity ds-severity--l${l.kind === 'TRIP' ? 3 : 2} t-chip`}>{l.kind}</span></td>
                      <td className="t-body-sm">{l.text}</td>
                      <td className="t-tag">{l.tag}</td>
                      <td className="t-value-sm">{l.op} {l.limit}</td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          ) : null}
        </Group>

        <Group title="Faults" href="#/faults">
          <Notes items={[
            'Instructor tool. It disturbs the simulated plant and nothing else. Only an INSTRUCTOR account can inject one, and each is logged under that account.',
            'The AI is not told which fault is on; it sees the readings only.',
            'Times are simulation time, so they pass faster at 10x and 60x. Size and speed of every fault are assumptions.',
          ]} />
          <div className="vw-scroll" tabIndex={0} role="region" aria-label="What each fault does">
            <table className="vw-table sim-table">
              <thead><tr>{['Fault', 'What happens', 'How it ends', 'What the AI can know'].map((t) => <th key={t} scope="col" className="t-heading-md">{t}</th>)}</tr></thead>
              <tbody>
                {Object.entries(WATCH).map(([id, w]) => (
                  <tr key={id}>
                    <th scope="row" className="t-body-md">{limits?.faults[id] ?? id}</th>
                    <td className="t-body-sm">{w.effect}</td>
                    <td className="t-body-sm">{w.end}</td>
                    <td className="t-body-sm">{w.ai}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        </Group>
      </Sheet>
    </div>
  )
}
