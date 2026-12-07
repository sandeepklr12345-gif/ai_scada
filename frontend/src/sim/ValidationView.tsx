import type { ReactNode } from 'react'
import { dataOf, POLL_SLOW_MS } from '../api/client'
import { Sheet } from '../design/components'
import { hrefOf } from '../app/route'
import { Section } from '../views/shared'
import '../views/views.css'
import { useSim, useSimState } from './client'
import type { AdviceOutcomes, ChanceCheck, CheckComparison, MachineCheck, SimLimits, SimState, SimTags, SimTransformer, SimValidation } from './client'
import { CoolingSection } from './cooling'
import { SimulatorGate } from './parts'

/* Every AI output of this run of the simulator, checked against what the plant did afterwards (GET /sim/validation,
   scripts/simulator/validation.py). Read-only. The truth is the simulator's own readings, not a real plant. */

const POLL_CHECKS_MS = 10_000
const RESULT: Record<CheckComparison, { text: string; tone: string }> = {
  LOWER_ERROR_THAN_BASELINE: { text: 'Closer than the baseline', tone: 'better' },
  NOT_LOWER_ERROR_THAN_BASELINE: { text: 'Not closer than the baseline', tone: 'worse' },
  TOO_FEW: { text: 'Too few outcomes yet', tone: 'few' },
}
const num = (v: number | null | undefined, digits = 2): string => (v === null || v === undefined ? '–' : (Math.abs(v) < 0.5 * 10 ** -digits ? 0 : v).toFixed(digits))
const share = (v: number | null | undefined): string => (v === null || v === undefined ? '–' : `${Math.round(v * 100)} %`)

function Result({ comparison }: { comparison: CheckComparison }) {
  const r = RESULT[comparison]
  return <span className={`fc-result--${r.tone}`}>{r.text}</span>
}

function Table({ label, head, children }: { label: string; head: string[]; children: ReactNode }) {
  return (
    <div className="vw-scroll fc-scores-wrap" tabIndex={0} role="region" aria-label={label}>
      <table className="vw-table sim-table fc-scores">
        <thead><tr>{head.map((text, i) => <th key={i} scope="col" className="t-heading-md">{text}</th>)}</tr></thead>
        <tbody>{children}</tbody>
      </table>
    </div>
  )
}

function Forecasts({ checks, titles }: { checks: SimValidation; titles: Record<string, { title: string; unit: string }> }) {
  return (
    <Section title="Forecasts (layer 1)">
      <Table label="Forecast checks" head={['Value', 'Horizon', 'Result', 'RMSE skill', 'AI RMSE', 'Persistence RMSE', 'AI bias', 'Inside AI interval', 'Forecasts']}>
        {checks.forecasts.map((f) => {
          const t = titles[f.tag]
          return (
            <tr key={`${f.tag}@${f.minutes}`}>
              <th scope="row" className="t-body-md">{t?.title ?? f.tag}{t?.unit ? ` (${t.unit})` : ''}</th>
              <td>{f.minutes} min</td>
              <td><Result comparison={f.comparison} /></td>
              <td>{num(f.rmse_skill)}</td>
              <td>{num(f.ai?.rmse, 3)}</td>
              <td>{num(f.persistence?.rmse, 3)}</td>
              <td>{num(f.ai?.bias, 3)}</td>
              <td>{share(f.inside_ai)}</td>
              <td>{f.n}</td>
            </tr>
          )
        })}
      </Table>
      <p className="t-caption fc-score-note">
        Each forecast is checked when its time comes against the 2-minute mean of the value, next to persistence (the
        value when the forecast was made) on the same forecasts. A result needs {checks.min_pairs} forecasts. Bias is
        measured minus forecast; the AI interval is meant to hold 80 %.
      </p>
    </Section>
  )
}

const chanceCell = (c: ChanceCheck) => (
  <>
    <td><Result comparison={c.comparison} /></td>
    <td>{num(c.brier_ai, 3)} / {num(c.brier_hours, 3)}</td>
    <td>{c.failed_within} of {c.n}</td>
  </>
)

function Machines({ checks, names }: { checks: SimValidation; names: Record<string, string> }) {
  const [week, month] = checks.outage_hours
  return (
    <Section title="Machine estimates (layer 2)">
      <Table label="Machine estimate checks" head={['Machine', 'Lives failed / maintained', 'Estimates', 'Remaining hours', 'Error AI / hours (h)', 'Inside AI range',
        `Outage within ${week} h`, 'Brier AI / hours', 'Failed', `Outage within ${month} h`, 'Brier AI / hours', 'Failed']}>
        {checks.machines.map((m: MachineCheck) => (
          <tr key={m.machine}>
            <th scope="row" className="t-body-md">{names[m.machine] ?? m.machine}</th>
            <td>{m.lives_failed} / {m.lives_maintained}</td>
            <td>{m.estimates}</td>
            <td><Result comparison={m.remaining.comparison} /></td>
            <td>{num(m.remaining.ai?.mae_hours, 0)} / {num(m.remaining.hours?.mae_hours, 0)}</td>
            <td>{share(m.remaining.ai?.inside)}</td>
            {chanceCell(m.chance['168'])}
            {chanceCell(m.chance['720'])}
          </tr>
        ))}
      </Table>
      <p className="t-caption fc-score-note">
        The baseline is the estimate from running hours alone. Remaining hours are checked only on lives that ended in a
        failure; the outage chance wherever the outcome is known (the machine failed, or ran that long without failing).
        A Brier score is lower when closer. One failed life lies behind many estimates, so read the count of lives first.
      </p>
    </Section>
  )
}

const OUTCOMES: [keyof AdviceOutcomes, string][] = [['CONFIRMED', 'Failed within the window'], ['NOT_CONFIRMED', 'Ran the window without failing'],
  ['CUT_BY_MAINTENANCE', 'Maintained first'], ['PENDING', 'Still open']]

function Proposals({ checks }: { checks: SimValidation }) {
  const { advice, warnings: w } = checks
  return (
    <Section title="Proposals and warnings (layer 3)">
      <Table label="Maintenance proposal checks" head={['Proposal', ...OUTCOMES.map(([, text]) => text), 'Confirmed share']}>
        {(['NOW', 'SOON'] as const).map((level) => (
          <tr key={level}>
            <th scope="row" className="t-body-md">{level} (within {checks.windows_hours[level]} running h)</th>
            {OUTCOMES.map(([key]) => <td key={key}>{advice.levels[level][key]}</td>)}
            <td>{share(advice.levels[level].confirmed_share)}</td>
          </tr>
        ))}
      </Table>
      <p className="t-caption fc-score-note">
        {advice.failures} machine failure{advice.failures === 1 ? '' : 's'} this run, {advice.failures_with_proposal} with a
        proposal before it. A proposal the operator acted on ends in maintenance, so its outcome stays unknown.
      </p>
      <Table label="Forecast warning checks" head={['Forecast warnings', 'Limit crossed in time', 'Not crossed', 'Unit stopped first', 'Waiting', 'Crossed share']}>
        <tr>
          <th scope="row" className="t-body-md">{w.warnings}</th>
          <td>{w.crossed}</td><td>{w.not_crossed}</td><td>{w.cut}</td><td>{w.waiting}</td><td>{share(w.crossed_share)}</td>
        </tr>
      </Table>
      <p className="t-caption fc-score-note">
        {w.crossings} alarm-limit crossing{w.crossings === 1 ? '' : 's'} of forecast values while forecasts ran,
        {' '}{w.crossings_warned} warned in the 30 minutes before ({share(w.warned_share)}).
      </p>
    </Section>
  )
}

export function ValidationView() {
  const state = useSimState()
  const checks = dataOf(useSim<SimValidation>('validation', POLL_CHECKS_MS))
  const tags = dataOf(useSim<SimTags>('tags', POLL_SLOW_MS))
  const transformer = dataOf(useSim<SimTransformer>('transformer', POLL_CHECKS_MS)) ?? null
  const faults = dataOf(useSim<SimLimits>('limits', POLL_SLOW_MS))?.faults ?? {}
  const titles = Object.fromEntries((tags?.tags ?? []).map((t) => [t.id, { title: t.title, unit: t.unit }]))
  return (
    <SimulatorGate state={state}>
      {(data: SimState) => {
        const names = Object.fromEntries(data.machines.map((m) => [m.id, m.title]))
        return (
          <div className="sim-view">
            <Sheet title="AI checks" meta={checks?.note ?? 'Every AI output of this run, checked against what the plant then did.'} />
            {checks === null ? (
              <p className="t-caption vw-loading" role="status">Waiting for the checks from the simulator…</p>
            ) : (
              <>
                <Forecasts checks={checks} titles={titles} />
                <Machines checks={checks} names={names} />
                <Proposals checks={checks} />
                <CoolingSection checks={checks.cooling} transformer={transformer} faults={faults} />
                <Section title="Research replay">
                  <p className="t-body-md fc-score-note">
                    The stored power forecasts of the historical replay are checked against the measured power on
                    the <a href={hrefOf('forecast')}>Load forecast</a> page.
                  </p>
                </Section>
              </>
            )}
          </div>
        )
      }}
    </SimulatorGate>
  )
}
