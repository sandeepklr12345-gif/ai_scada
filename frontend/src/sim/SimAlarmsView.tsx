import { isStale, seriesTags } from './telemetry'
import { stateLabel } from '../design/stateLabel'
import { ChartFrame, Missing, Page, Section } from '../design/Operator'
import { useState } from 'react'
import type { ReactNode } from 'react'
import { POLL_SLOW_MS, dataOf } from '../api/client'
import type { Resource } from '../api/client'
import { linePath, niceScale } from '../views/chart'
import '../views/views.css'
import { AdviceList } from './advice'
import { POLL_LOG_MS, digitsOf, simClock, simValue, useSim, useSimState } from './client'
import type { SimAlarm, SimCommands, SimEvents, SimHealth, SimSeries, SimTags, SimTransformer } from './client'
import { CoolingAdviceList } from './cooling'
import { CommandButton, LargeDialog, SimulatorGate } from './parts'

const KINDS = ['ALL', 'TRIP', 'ALARM', 'SEQUENCE', 'COMMAND', 'MAINTENANCE', 'ADVICE', 'ACCESS'] as const
const LIMIT = 200
const KIND_LEVEL: Record<string, 2 | 3> = { TRIP: 3, ALARM: 2 }

/** Active and new is the strongest mark; the words say it, the colour only repeats it. */
function AlarmMark({ alarm }: { alarm: SimAlarm }) {
  const level = alarm.state === 'ACTIVE' && !alarm.acknowledged ? 2 : 1
  return <span className={`dx-state dx-state--l${level} dx-small`}>{stateLabel(alarm.state)} · {alarm.acknowledged ? 'Acknowledged' : 'New'}</span>
}

function Table({ caption, head, children }: { caption: string; head: string[]; children: ReactNode }) {
  return (
    <div className="vw-scroll vw-scroll--log" tabIndex={0} role="region" aria-label={caption}>
      <table className="vw-table sim-table">
        <thead>
          <tr>{head.map((text) => <th key={text} scope="col" className="dx-h3">{text}</th>)}</tr>
        </thead>
        <tbody>{children}</tbody>
      </table>
    </div>
  )
}

const TREND = { w: 1000, h: 400, l: 64, r: 24, t: 16, b: 28 }
/** Minutes of history before the alarm started, so the chart shows the value on its way to the limit. */
const LEAD_MIN = 10

/** The alarm's tag from a little before the alarm started until now, with the limit it crossed. */
function AlarmTrend({ alarm, now, stale }: { alarm: SimAlarm; now: number; stale: boolean }) {
  const tag = dataOf(useSim<SimTags>('tags', POLL_SLOW_MS))?.tags.find((t) => t.id === alarm.tag)
  const unit = tag?.unit ?? ''
  const minutes = Math.min(1440, Math.ceil((now - alarm.since_s) / 60) + LEAD_MIN)
  const series = useSim<SimSeries>(`series?tags=${seriesTags([alarm.tag])}&minutes=${minutes}&points=400`, 2_000)
  const rows = dataOf(series)?.rows ?? []
  const values = rows.map((row) => isStale(alarm.tag, row) ? null : row[alarm.tag] ?? null)
  const known = values.filter((v): v is number => v !== null)
  const low = Math.min(alarm.limit, ...known)
  const high = Math.max(alarm.limit, ...known)
  const pad = Math.max((high - low) * 0.08, 2 * 10 ** -digitsOf(unit))
  const scale = niceScale(low - pad, high + pad, 8)
  const { w: W, h: H, l: L, r: R, t: T, b: B } = TREND
  const from = now - minutes * 60
  const x = (clock: number) => L + ((clock - from) / (now - from)) * (W - L - R)
  const y = (v: number) => T + (H - T - B) * (1 - (v - scale.lo) / (scale.hi - scale.lo))
  const peak = known.length > 0 ? (alarm.value >= alarm.limit ? Math.max(...known) : Math.min(...known)) : null
  return (
    <ChartFrame
      title={tag?.title ?? alarm.tag}
      unit={unit}
      connected={rows.length > 1}
      reason={series.status === 'error' ? `the history route did not answer (${series.message})` : 'loading the history'}
      legend={
        <>
          <span><svg width="28" height="8" aria-hidden="true"><line className="fc-line fc-line--measured" x1="0" x2="28" y1="4" y2="4" /></svg>Value</span>
          <span><svg width="28" height="8" aria-hidden="true"><line className="sim-limit" x1="0" x2="28" y1="4" y2="4" /></svg>Alarm limit {simValue(alarm.limit, unit)}</span>
          <span><svg width="10" height="12" aria-hidden="true"><line className="sim-since" x1="5" x2="5" y1="0" y2="12" /></svg>Alarm started {simClock(alarm.since_s)}</span>
        </>
      }
    >
      <svg viewBox={`0 0 ${W} ${H}`} role="img" aria-label={`${tag?.title ?? alarm.tag} from ${LEAD_MIN} minutes before the alarm until now, with the alarm limit`}>
        {scale.ticks.map((tick) => (
          <g key={tick}>
            <line className="fc-grid" x1={L} x2={W - R} y1={y(tick)} y2={y(tick)} />
            <text className="fc-tick" x={L - 8} y={y(tick)} textAnchor="end" dominantBaseline="central">{tick}</text>
          </g>
        ))}
        {[0, 0.25, 0.5, 0.75, 1].map((share) => (
          <text key={share} className="fc-tick" x={L + share * (W - L - R)} y={H - 7} textAnchor={share === 0 ? 'start' : share === 1 ? 'end' : 'middle'}>{simClock(from + share * (now - from))}</text>
        ))}
        <line className="sim-limit" x1={L} x2={W - R} y1={y(alarm.limit)} y2={y(alarm.limit)} />
        <line className="sim-since" x1={x(alarm.since_s)} x2={x(alarm.since_s)} y1={T} y2={H - B} />
        <path className="fc-line fc-line--measured" d={linePath(values, (i) => x(rows[i].clock_s), y)} />
      </svg>
      <dl className="sim-facts">
        <div><dt className="dx-small">Value now</dt><dd className="dx-value">{stale ? 'Export meter stale' : `${simValue(alarm.value, unit)} ${unit}`}</dd></div>
        <div><dt className="dx-small">Alarm limit</dt><dd className="dx-value">{simValue(alarm.limit, unit)} {unit}</dd></div>
        <div><dt className="dx-small">{alarm.value >= alarm.limit ? 'Highest' : 'Lowest'} in this window</dt><dd className="dx-value">{peak === null ? '–' : `${simValue(peak, unit)} ${unit}`}</dd></div>
        <div><dt className="dx-small">Alarm started</dt><dd className="dx-value">{simClock(alarm.since_s)}, {alarm.state === 'ACTIVE' ? 'still active' : 'cleared'}, {alarm.acknowledged ? 'acknowledged' : 'not acknowledged'}</dd></div>
      </dl>
    </ChartFrame>
  )
}

const missing = (resource: Resource<unknown>, what: string) =>
  resource.status === 'error' ? <Missing reason={`${what}: ${resource.message}`} /> : <p className="dx-small vw-loading">Loading {what}…</p>

const argsText = (args: Record<string, unknown>) => Object.entries(args).map(([key, value]) => `${key}=${String(value)}`).join(', ')

export function SimAlarmsView() {
  const state = useSimState()
  const [kind, setKind] = useState<(typeof KINDS)[number]>('ALL')
  const [opened, setOpened] = useState<string | null>(null)
  const events = useSim<SimEvents>(`events?limit=${LIMIT}${kind === 'ALL' ? '' : `&kind=${kind}`}`, POLL_LOG_MS)
  const commands = useSim<SimCommands>(`commands?limit=${LIMIT}`, POLL_LOG_MS)
  const health = useSim<SimHealth>('health', POLL_LOG_MS)
  const healthData = dataOf(health)
  const transformer = useSim<SimTransformer>('transformer', POLL_LOG_MS)
  const transformerData = dataOf(transformer)
  const eventRows = dataOf(events)?.events
  const commandRows = dataOf(commands)?.commands
  return (
    <SimulatorGate state={state}>
      {(data) => (
        <div className="sim-view">
          <Page title="Alarms and log" />

          <Section title="Alarms now">
            {data.alarms.length === 0 ? (
              <p className="dx-body vw-note">No alarm is active or waiting to be acknowledged.</p>
            ) : (
              <Table caption="Alarms now" head={['Since', 'State', 'Alarm', 'Value', 'Limit', 'Tag', 'Acknowledge']}>
                {data.alarms.map((alarm) => (
                  <tr key={alarm.id} className="sim-row--open" onClick={() => setOpened(alarm.id)}>
                    <td className="dx-value-sm">{simClock(alarm.since_s)}</td>
                    <td><AlarmMark alarm={alarm} /></td>
                    <td><button type="button" className="sim-rowbutton dx-body" onClick={(event) => { event.stopPropagation(); setOpened(alarm.id) }} title="Click to see its trend">{alarm.text}</button></td>
                    <td className="dx-value">{isStale(alarm.tag, data.tags) ? 'Export meter stale' : alarm.value}</td>
                    <td className="dx-value-sm">{alarm.limit}</td>
                    <td className="dx-tag-text">{alarm.tag}</td>
                    <td onClick={(event) => event.stopPropagation()}>{alarm.acknowledged ? <span className="dx-small">done</span> : <CommandButton label="Acknowledge" name={`Acknowledge: ${alarm.text}`} action="acknowledge" args={{ alarm: alarm.id }} />}</td>
                  </tr>
                ))}
              </Table>
            )}
            {/* Shown while its alarm is listed: an alarm that leaves the list closes its chart. */}
            {(() => {
              const alarm = data.alarms.find((a) => a.id === opened)
              return <LargeDialog title={alarm?.text ?? 'Alarm'} open={alarm !== undefined} onClose={() => setOpened(null)}>{() => (alarm ? <AlarmTrend alarm={alarm} now={data.clock_s} stale={isStale(alarm.tag, data.tags)} /> : null)}</LargeDialog>
            })()}
          </Section>

          <Section title="AI advice" aside={<a className="vw-link dx-small" href="#/health">Open Machine health</a>}>
            {healthData ? <AdviceList health={healthData} limit={5} empty="No proposal since the simulator started." /> : missing(health, 'AI advice')}
          </Section>

          <Section title="Transformer cooling advice" aside={<a className="vw-link dx-small" href="#/plant">Open the transformer on Plant</a>}>
            {transformerData ? (
              <CoolingAdviceList data={transformerData} limit={5} empty="No cooling advisory since the simulator started." />
            ) : (
              missing(transformer, 'Transformer cooling advice')
            )}
          </Section>

          <Section
            title="Event log"
            aside={
              <div className="dx-toggle" role="group" aria-label="Kind of event">
                {KINDS.map((value) => (
                  <button key={value} type="button" aria-pressed={kind === value} className={kind === value ? 'is-on' : ''} onClick={() => setKind(value)}>{stateLabel(value)}</button>
                ))}
              </div>
            }
          >
            {eventRows === undefined ? missing(events, 'events') : eventRows.length === 0 ? (
              <p className="dx-body vw-note">No event of this kind since the simulator started.</p>
            ) : (
              <Table caption="Event log" head={['Simulation clock', 'Kind', 'Event']}>
                {eventRows.map((row) => (
                  <tr key={row.id}>
                    <td className="dx-value-sm">{simClock(row.clock_s)}</td>
                    <td><span className={`dx-state dx-state--l${KIND_LEVEL[row.kind] ?? 1} dx-small`}>{stateLabel(row.kind)}</span></td>
                    <td className="dx-body">{row.text}</td>
                  </tr>
                ))}
              </Table>
            )}
          </Section>

          <Section title="Command log">
            {commandRows === undefined ? missing(commands, 'commands') : commandRows.length === 0 ? (
              <p className="dx-body vw-note">No command since the simulator started.</p>
            ) : (
              <Table caption="Command log" head={['Simulation clock', 'Operator', 'Command', 'Result', 'Answer']}>
                {commandRows.map((row) => (
                  <tr key={row.id}>
                    <td className="dx-value-sm">{simClock(row.clock_s)}</td>
                    <td className="dx-body">{row.operator}</td>
                    <td className="dx-tag-text">{row.action} {argsText(row.args)}</td>
                    <td className="dx-small">{stateLabel(row.result)}</td>
                    <td className="dx-small">{row.text}</td>
                  </tr>
                ))}
              </Table>
            )}
          </Section>
        </div>
      )}
    </SimulatorGate>
  )
}
