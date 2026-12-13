import { stateLabel } from '../design/stateLabel'
import { GroupRows, Missing, Reading, Section } from '../design/Operator'
import type { ReactNode } from 'react'
import { simClock, simValue } from './client'
import type { CoolingChecks, CoolingDetector, CoolingStatus, SimCoolingAdvice, SimTransformer } from './client'
import { CommandButton } from './parts'

/* The step-up transformer's cooling monitor on screen (GET /sim/transformer and the cooling part of /sim/validation).
   It advises only: an answer is logged and changes nothing in the plant. Everything here is the simulator reading
   itself; the study's verdict is shown with the condition under which it does not hold. */

const DETECTORS: readonly CoolingDetector[] = ['D2', 'D0_lowered', 'D0', 'D1', 'sensor']
const DETECTOR_TEXT: Record<CoolingDetector, string> = {
  D0: 'Fixed alarm',
  D0_lowered: 'Lowered fixed alarm',
  D1: 'Running-signal rule',
  D2: 'Thermal model',
  sensor: 'Sensor check',
}
const STATUS: Record<CoolingStatus, { text: string; level: 1 | 2 | 3 }> = {
  NORMAL: { text: 'Normal', level: 1 },
  LEARNING: { text: 'Learning', level: 1 },
  INSUFFICIENT_EVIDENCE: { text: 'Insufficient evidence', level: 1 },
  SENSOR_SUSPECT: { text: 'Sensor suspect', level: 2 },
  COOLING_WARNING: { text: 'Cooling warning', level: 3 },
}
const KIND_TEXT: Record<SimCoolingAdvice['kind'], string> = { cooling: 'Cooling', signal: 'Cooler signal', sensor: 'Sensor' }
const degrees = (value: number | null | undefined): string | null => simValue(value ?? null, '°C')

/** In study terms: D2 came before the lowered alarm on most varied-load runs, not on every run. */
const STUDY_CAVEAT =
  'In the study the thermal model warned before the lowered fixed alarm on 88 % of the blocked and fouled runs, which had changing loads. At a steady full load the lowered alarm can warn first. The fixed alarm itself never fired in the study.'

export function StatusMark({ status }: { status: CoolingStatus }) {
  const s = STATUS[status]
  return <span className={`dx-state dx-state--l${s.level} dx-small`}>{s.text}</span>
}

const firedText = (detectors: Partial<Record<CoolingDetector, number | null>>): string => {
  const on = DETECTORS.filter((d) => detectors[d] !== null && detectors[d] !== undefined)
  return on.length === 0 ? 'none' : on.map((d) => `${DETECTOR_TEXT[d]} since ${simClock(detectors[d]!)}`).join('; ')
}

/** A row whose value is a sentence: body text, left-aligned under its label, not a right-aligned figure. */
function TextRow({ label, text }: { label: string; text: string }) {
  return (
    <div className="dx-reading sim-textrow">
      <dt className="dx-small">{label}</dt>
      <dd className="dx-small">{text}</dd>
    </div>
  )
}

/** Accept and Reject write the answer to the log. Neither moves a cooler or changes the monitor. */
export function CoolingAdviceList({ data, limit, empty }: { data: SimTransformer; limit?: number; empty: string }) {
  if (data.monitor !== 'ready' && data.advice.length === 0) return <Missing reason={`Cooling monitor: ${data.monitor}.`} />
  const rows = limit ? data.advice.slice(0, limit) : data.advice
  return (
    <>
      {rows.length === 0 ? (
        <p className="dx-body vw-note">{empty}</p>
      ) : (
        <ol className="sim-advice" aria-label="Cooling advisories, newest first">
          {rows.map((a) => {
            const e = a.evidence
            return (
              <li key={a.id}>
                <header>
                  <span className={`dx-state dx-state--l${a.status === 'OPEN' ? (a.kind === 'sensor' ? 2 : 3) : 1} dx-small`}>{KIND_TEXT[a.kind]}</span>
                  <strong className="dx-h3">{a.component}</strong>
                  <span className="dx-small">{stateLabel(a.status)}</span>
                  <span className="dx-small dx-ink3">No. {a.id}, raised at {simClock(a.raised_s)}</span>
                </header>
                <p className="dx-body">{a.text}.</p>
                <p className="dx-small dx-ink3">
                  When raised: top oil {degrees(e.measured_top_oil_c) ?? '–'} °C
                  {e.expected_top_oil_c !== undefined && e.expected_top_oil_c !== null ? `, expected ${degrees(e.expected_top_oil_c)} °C` : ''}
                  {e.band_c ? ` (band ${degrees(e.band_c[0])} to ${degrees(e.band_c[1])} °C)` : ''}, loading {simValue(e.loading_pct ?? null, '%') ?? '–'} %,
                  air {degrees(e.air_c) ?? '–'} °C, cooler groups commanded {e.commanded ?? '–'}, running {e.running ?? '–'}.
                  {' '}Fired: {firedText(e.detectors)}.
                </p>
                {a.status === 'OPEN' ? (
                  <div className="sim-buttons">
                    <CommandButton label="Accept" kind="main" name={`Accept cooling advisory ${a.id}`} action="cooling_advice" args={{ advice: a.id, decision: 'accept' }} />
                    <CommandButton label="Reject" name={`Reject cooling advisory ${a.id}`} action="cooling_advice" args={{ advice: a.id, decision: 'reject' }} />
                  </div>
                ) : (
                  <p className="dx-small dx-ink3">
                    {a.decided_by ? `Answered by ${a.decided_by} at ${simClock(a.decided_s) ?? ''}. ` : ''}
                    {a.closed ? `Ended: ${a.closed}.` : ''}
                  </p>
                )}
              </li>
            )
          })}
        </ol>
      )}
      <p className="dx-small vw-note">The monitor advises; the operator decides. It never starts or stops a cooler.</p>
    </>
  )
}

/** The inspector's blocks for the transformer: cooler groups, the monitor's evidence and the study's verdict. */
export function TransformerBlocks({ data }: { data: SimTransformer | null }) {
  if (data === null) {
    return (
      <GroupRows title="Cooling monitor">
        <Reading label="Status" value={null} reason="the simulator did not answer for the transformer" />
      </GroupRows>
    )
  }
  const outlook = data.thermal_outlook
  const spill = data.spill_forecast
  const v = data.view
  const open = data.advice.filter((a) => a.status === 'OPEN')
  const why = v?.reason ?? data.monitor
  return (
    <>
      {spill && (
        <GroupRows title="Oil leak outlook">
          <TextRow label="Maintenance advisory" text={{
            collecting: 'Waiting for a full minute of consistent readings.',
            steady: 'Oil is steady. Check any remaining spill alarms.',
            rising: 'Oil is accumulating. Review the simulated leak before the warning limit.',
            reached: 'Access-area oil has reached the warning limit. Review the spill alarm.',
            missing: 'Access-area oil reading unavailable.',
          }[spill.status]} />
          <Reading label="Access-area limit" value={spill.limit_kg.toString()} unit="kg" />
          {spill.rate_kg_h != null && <Reading label="Accumulation rate" value={spill.rate_kg_h.toFixed(2)} unit="kg/h" />}
          {spill.seconds_to_limit != null && (
            <Reading label="Time to limit at this rate" value={String(spill.seconds_to_limit)} unit="s" />
          )}
        </GroupRows>
      )}
      {outlook && (
        <GroupRows title="Insulation ageing outlook">
          <TextRow label="Thermal review" text={{
            unavailable: 'Waiting for reliable winding readings and a valid cooling model.',
            collecting: 'Collecting five consecutive minutes of valid readings.',
            normal: 'Projected ageing is within one reference day.',
            accelerated: 'Projected ageing exceeds one reference day. Review loading and cooling trends.',
          }[outlook.status]} />
          {outlook.equivalent_hours != null && (
            <Reading label="Equivalent ageing over 24 h at the recent rate"
              value={outlook.equivalent_hours.toFixed(2)} unit="h" />
          )}
        </GroupRows>
      )}
      {data.latest_interruption && (
        <GroupRows title="Latest transformer outage">
          <TextRow label="First trip" text={data.latest_interruption.cause} />
          <Reading label="Grid connection" value={data.latest_interruption.end_s === null ? 'Interrupted' : 'Restored'} />
          <Reading label="Time disconnected" value={String(data.latest_interruption.duration_s)} unit="s" />
          <Reading label="Export before trip" value={data.latest_interruption.pre_trip_mw.toFixed(2)} unit="MW" />
          <Reading label="Estimated missed export at pre-trip power" value={data.latest_interruption.estimated_mwh.toFixed(2)} unit="MWh" />
        </GroupRows>
      )}
      {Boolean(data.previous_interruptions?.length) && (
        <GroupRows title="Previous transformer outages this run">
          {data.previous_interruptions?.map((event) => (
            <TextRow key={event.start_s} label={`Trip at ${simClock(event.start_s)}`}
              text={`${event.cause}. Restored at ${simClock(event.end_s)} after ${event.duration_s} s. Estimated missed export ${event.estimated_mwh.toFixed(2)} MWh.`} />
          ))}
        </GroupRows>
      )}
      <GroupRows title="Cooler groups">
        {data.groups.map((g) => (
          <Reading
            key={g.group}
            label={`Group ${g.group}${g.standby ? ' (standby)' : ''}`}
            value={g.commanded && !g.running ? 'Commanded, NOT running' : g.running ? 'Running' : 'Stopped'}
          />
        ))}
        <Reading label="Energised" value={data.energised ? 'Yes' : 'No'} />
      </GroupRows>
      <GroupRows title="Cooling monitor" href="#/sim-checks">
        <div className="dx-reading">
          <dt className="dx-small">Status</dt>
          <dd>{v ? <StatusMark status={v.status} /> : <Missing compact reason={data.monitor} />}</dd>
        </div>
        {data.thermal_model_extrapolated && <TextRow label="Model range" text="Oil inventory is below the simulated thermal model’s range. Temperature and ageing estimates are extrapolated." />}
        <Reading label="Top oil, measured" value={degrees(v?.measured_top_oil_c)} unit="°C" reason={why} />
        <Reading label="Top oil, expected" value={degrees(v?.expected_top_oil_c)} unit="°C" reason={v?.reason ?? 'not yet: the model restarts from the measured value'} />
        <Reading label="Healthy band" value={v?.band_c ? `${degrees(v.band_c[0])} to ${degrees(v.band_c[1])}` : null} unit="°C" reason={v?.reason ?? 'not yet'} />
        <Reading label="Winding minus top oil" value={simValue(v?.measured_gradient_k ?? null, 'K')} unit="K" reason={why} />
        <Reading label="Expected" value={simValue(v?.expected_gradient_k ?? null, 'K')} unit="K" reason={v?.reason ?? 'not yet'} />
        {v ? <TextRow label="Detectors on" text={firedText(v.detectors)} /> : <Reading label="Detectors on" value={null} reason={why} />}
        {v?.check ? <TextRow label="Proposed check" text={v.check} /> : null}
        {data.model ? <TextRow label="Model" text={data.model.basis} /> : <Reading label="Model" value={null} reason={data.monitor} />}
        <TextRow label="Thresholds" text={data.thresholds.source === 'provisional' ? `Provisional: ${data.thresholds.why}` : 'Frozen by the study'} />
      </GroupRows>
      {open.length > 0 ? (
        <GroupRows title="Open advisory" href="#/sim-alarms">
          {open.map((a) => (
            <div key={a.id} className="dx-reading sim-textrow">
              <dt className="dx-small">No. {a.id}, {KIND_TEXT[a.kind].toLowerCase()}</dt>
              <dd>
                <span className="dx-small">{a.text}</span>
                <div className="sim-buttons">
                  <CommandButton label="Accept" kind="main" name={`Accept cooling advisory ${a.id}`} action="cooling_advice" args={{ advice: a.id, decision: 'accept' }} />
                  <CommandButton label="Reject" name={`Reject cooling advisory ${a.id}`} action="cooling_advice" args={{ advice: a.id, decision: 'reject' }} />
                </div>
              </dd>
            </div>
          ))}
        </GroupRows>
      ) : null}
      <GroupRows title="Study verdict" href="#/sim-checks">
        <Reading label="Research claim" value={data.study?.claim ?? null} reason="the study report is missing" />
        {data.study ? <TextRow label="Holds when" text={STUDY_CAVEAT} /> : null}
      </GroupRows>
    </>
  )
}

const hours = (seconds: number | null): string => (seconds === null ? '–' : seconds < 3600 ? `${Math.max(1, Math.round(seconds / 60))} min` : `${(seconds / 3600).toFixed(1)} h`)
/** Below one healthy day the Poisson bound says nothing useful (thousands per day), so it is held back. */
const MIN_HEALTHY_DAYS = 1
const boundText = (days: number, bound: number | null): string =>
  days < MIN_HEALTHY_DAYS ? `after ${MIN_HEALTHY_DAYS} healthy day` : bound === null ? '–' : bound.toFixed(3)
const RULE_TEXT: Record<number, string> = {
  1: 'Thermal model false alarms, 95 % upper bound',
  2: 'Thermal model finds fouling 20/30 % and blocked 70/90 %',
  3: 'Thermal model before the lowered alarm, or without it',
  4: 'Sensor drift not shown as a cooling fault',
}
const ruleValue = (r: { id: number; value: number; limit?: number }): string =>
  r.id === 1 ? `1 per ${Math.round(1 / r.value)} days${r.limit ? ` (limit 1 per ${Math.round(1 / r.limit)} days)` : ''}` : `${Math.round(r.value * 100)} %`

function Table({ label, head, children }: { label: string; head: string[]; children: ReactNode }) {
  return (
    <div className="vw-scroll fc-scores-wrap" tabIndex={0} role="region" aria-label={label}>
      <table className="vw-table sim-table fc-scores">
        <thead><tr>{head.map((text, i) => <th key={i} scope="col" className="dx-h3">{text}</th>)}</tr></thead>
        <tbody>{children}</tbody>
      </table>
    </div>
  )
}

/** The AI checks page's transformer section: the study's verdict, then this run's instructor faults and false alarms. */
export function CoolingSection({ checks, transformer, faults }: { checks: CoolingChecks | undefined; transformer: SimTransformer | null; faults: Record<string, string> }) {
  const study = transformer?.study ?? null
  return (
    <Section title="Transformer cooling monitor" aside={<a className="vw-link dx-small" href="#/plant">Open the transformer on Plant</a>}>
      {study ? (
        <>
          <p className="dx-body fc-score-note">
            Declared study on simulated runs, tested once: research claim <strong>{study.claim}</strong>. {STUDY_CAVEAT}
          </p>
          <Table label="Study pass rules" head={['Rule', 'Result', 'Passed']}>
            {study.pass_rules.map((r) => (
              <tr key={r.id}>
                <th scope="row" className="dx-body">{r.id}. {RULE_TEXT[r.id] ?? ''}</th>
                <td className="dx-value-sm">{ruleValue(r)}{r.runs ? ` of ${r.runs} runs` : ''}</td>
                <td>{r.passed ? 'Yes' : 'No'}</td>
              </tr>
            ))}
          </Table>
          <p className="dx-small fc-score-note">{study.note} Report: {study.report}.</p>
        </>
      ) : (
        <Missing reason="The study report is missing." />
      )}
      {checks === undefined ? (
        <Missing reason="This simulator does not score the transformer." />
      ) : (
        <>
          <Table label="Transformer faults this run" head={['Instructor fault', 'On', 'Off', ...DETECTORS.map((d) => DETECTOR_TEXT[d])]}>
            {checks.faults.length === 0 ? (
              <tr><td colSpan={2 + DETECTORS.length + 1} className="dx-body">No transformer fault this run. Inject one on the Fault injection page.</td></tr>
            ) : (
              checks.faults.map((f) => (
                <tr key={`${f.fault}-${f.on_s}`}>
                  <th scope="row" className="dx-body">{faults[f.fault] ?? f.fault}</th>
                  <td className="dx-value-sm">{simClock(f.on_s)}</td>
                  <td className="dx-value-sm">{f.off_s === null ? 'still on' : simClock(f.off_s)}</td>
                  {DETECTORS.map((d) => <td key={d} className="dx-value-sm">{f.delay_s[d] === null ? (f.off_s === null ? 'not yet' : 'none') : hours(f.delay_s[d])}</td>)}
                </tr>
              ))
            )}
          </Table>
          <p className="dx-small fc-score-note">
            Delay from the fault to each detector's first alarm. {checks.definitions.detection} {checks.definitions.episode}
          </p>
          <Table label="Transformer false alarms this run" head={['Detector', 'False alarms', 'Healthy days', '95 % upper bound per day']}>
            {DETECTORS.map((d) => (
              <tr key={d}>
                <th scope="row" className="dx-body">{DETECTOR_TEXT[d]}</th>
                <td>{checks.false_alarms[d].count}</td>
                <td className="dx-value-sm">{checks.healthy_days.toFixed(2)}</td>
                <td className="dx-value-sm">{boundText(checks.healthy_days, checks.false_alarms[d].upper95_per_day)}</td>
              </tr>
            ))}
          </Table>
          <p className="dx-small fc-score-note">{checks.definitions.false_alarm} A run of a few simulated days says little; the study's numbers are above.</p>
        </>
      )}
    </Section>
  )
}
