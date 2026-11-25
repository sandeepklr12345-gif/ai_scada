import { useState } from 'react'
import type { ReactNode } from 'react'
import { dataOf } from '../api/client'
import type { Resource } from '../api/client'
import { NotConnected, OriginChip, Sheet, SourceBadge } from '../design/components'
import { Section } from '../views/shared'
import '../views/views.css'
import { AdviceList } from './advice'
import { POLL_LOG_MS, simClock, useSim, useSimState } from './client'
import type { SimAlarm, SimCommands, SimEvents, SimHealth } from './client'
import { CommandBar, CommandButton, SimulatorGate, UnitStrip } from './parts'

const KINDS = ['ALL', 'TRIP', 'ALARM', 'SEQUENCE', 'COMMAND', 'MAINTENANCE', 'ADVICE'] as const
const LIMIT = 200
const KIND_LEVEL: Record<string, 2 | 3> = { TRIP: 3, ALARM: 2 }

/** Active and new is the strongest mark; the words say it, the colour only repeats it. */
function AlarmMark({ alarm }: { alarm: SimAlarm }) {
  const level = alarm.state === 'ACTIVE' && !alarm.acknowledged ? 2 : 1
  return <span className={`ds-severity ds-severity--l${level} t-chip`}>{alarm.state} · {alarm.acknowledged ? 'ACKNOWLEDGED' : 'NEW'}</span>
}

function Table({ caption, head, children }: { caption: string; head: string[]; children: ReactNode }) {
  return (
    <div className="vw-scroll vw-scroll--log" tabIndex={0} role="region" aria-label={caption}>
      <table className="vw-table sim-table">
        <thead>
          <tr>{head.map((text) => <th key={text} scope="col" className="t-heading-md">{text}</th>)}</tr>
        </thead>
        <tbody>{children}</tbody>
      </table>
    </div>
  )
}

const missing = (resource: Resource<unknown>, what: string) =>
  resource.status === 'error' ? <NotConnected reason={`${what}: ${resource.message}`} /> : <p className="t-caption vw-loading">Loading {what}…</p>

const argsText = (args: Record<string, unknown>) => Object.entries(args).map(([key, value]) => `${key}=${String(value)}`).join(', ')

export function SimAlarmsView() {
  const state = useSimState()
  const [kind, setKind] = useState<(typeof KINDS)[number]>('ALL')
  const events = useSim<SimEvents>(`events?limit=${LIMIT}${kind === 'ALL' ? '' : `&kind=${kind}`}`, POLL_LOG_MS)
  const commands = useSim<SimCommands>(`commands?limit=${LIMIT}`, POLL_LOG_MS)
  const health = useSim<SimHealth>('health', POLL_LOG_MS)
  const healthData = dataOf(health)
  const eventRows = dataOf(events)?.events
  const commandRows = dataOf(commands)?.commands
  return (
    <SimulatorGate state={state}>
      {(data) => (
        <div className="sim-view">
          <Sheet title="Alarms and Log" meta={<SourceBadge source="sim" />}>
            <UnitStrip data={data} />
            <CommandBar />
          </Sheet>

          <Section title="Alarms now" aside={<OriginChip origin="SIMULATED" />}>
            {data.alarms.length === 0 ? (
              <p className="t-body-md vw-note">No alarm is active or waiting to be acknowledged.</p>
            ) : (
              <Table caption="Alarms now" head={['Since', 'State', 'Alarm', 'Value', 'Limit', 'Tag', 'Acknowledge']}>
                {data.alarms.map((alarm) => (
                  <tr key={alarm.id}>
                    <td className="t-value-sm">{simClock(alarm.since_s)}</td>
                    <td><AlarmMark alarm={alarm} /></td>
                    <td className="t-body-md">{alarm.text}</td>
                    <td className="t-value-md">{alarm.value}</td>
                    <td className="t-value-sm">{alarm.limit}</td>
                    <td className="t-tag">{alarm.tag}</td>
                    <td>{alarm.acknowledged ? <span className="t-caption">done</span> : <CommandButton label="Acknowledge" name={`Acknowledge: ${alarm.text}`} action="acknowledge" args={{ alarm: alarm.id }} />}</td>
                  </tr>
                ))}
              </Table>
            )}
            <p className="t-caption vw-note">An alarm leaves the list when it has cleared and been acknowledged. All limits are assumptions of the simulator.</p>
          </Section>

          <Section title="AI advice" aside={<a className="vw-link t-body-sm" href="#/health">Open Machine Health</a>}>
            {healthData ? <AdviceList health={healthData} limit={5} empty="No proposal since the simulator started." /> : missing(health, 'AI advice')}
          </Section>

          <Section
            title="Event log"
            aside={
              <div className="ds-toggle" role="group" aria-label="Kind of event">
                {KINDS.map((value) => (
                  <button key={value} type="button" aria-pressed={kind === value} className={kind === value ? 'is-on' : ''} onClick={() => setKind(value)}>{value}</button>
                ))}
              </div>
            }
          >
            {eventRows === undefined ? missing(events, 'events') : eventRows.length === 0 ? (
              <p className="t-body-md vw-note">No event of this kind since the simulator started.</p>
            ) : (
              <Table caption="Event log" head={['Simulation clock', 'Kind', 'Event', 'Written (UTC)']}>
                {eventRows.map((row) => (
                  <tr key={row.id}>
                    <td className="t-value-sm">{simClock(row.clock_s)}</td>
                    <td><span className={`ds-severity ds-severity--l${KIND_LEVEL[row.kind] ?? 1} t-chip`}>{row.kind}</span></td>
                    <td className="t-body-md">{row.text}</td>
                    <td className="t-value-sm">{row.utc.slice(0, 19).replace('T', ' ')}</td>
                  </tr>
                ))}
              </Table>
            )}
          </Section>

          <Section title="Command log">
            {commandRows === undefined ? missing(commands, 'commands') : commandRows.length === 0 ? (
              <p className="t-body-md vw-note">No command since the simulator started.</p>
            ) : (
              <Table caption="Command log" head={['Simulation clock', 'Operator', 'Command', 'Result', 'Answer']}>
                {commandRows.map((row) => (
                  <tr key={row.id}>
                    <td className="t-value-sm">{simClock(row.clock_s)}</td>
                    <td className="t-body-md">{row.operator}</td>
                    <td className="t-tag">{row.action} {argsText(row.args)}</td>
                    <td className="t-chip">{row.result}</td>
                    <td className="t-body-sm">{row.text}</td>
                  </tr>
                ))}
              </Table>
            )}
            <p className="t-caption vw-note">{dataOf(commands)?.operator_note} The newest {LIMIT} lines of this run are shown; the simulator’s file keeps more.</p>
          </Section>
        </div>
      )}
    </SimulatorGate>
  )
}
