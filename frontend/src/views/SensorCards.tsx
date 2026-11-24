import { POLL_SLOW_MS, dataOf, useResource } from '../api/client'
import type { Baseline, Contract, Interval, Unit1Card, Unit1Sensor, Unit2Card } from '../api/types'
import { NotConnected, OriginChip, ReadinessChip, Sheet, SourceBadge } from '../design/components'
import { fmt, percent, shortHash, utcStamp } from '../app/format'
import { hrefOf, lineageHref } from '../app/route'
import { FailedRoutes, QualityFlags, Section } from './shared'
import './views.css'

type Row = {
  key: string
  tier: string
  model: string
  inputs: string[]
  rmse: number
  unit: string
  r2: number
  ratio: [string, Interval][]
  coverage: [string, Interval][]
  notReady: number
  s1: boolean
  s2: boolean
  passes: boolean
}

const interval = (iv: Interval, digits: number, pct = false): string => {
  const f = (v: number) => (pct ? (percent(v, 0) ?? '') : (fmt(v, digits) ?? ''))
  return `${f(iv.point)} (${f(iv.ci95[0])} to ${f(iv.ci95[1])})`
}

function Criterion({ met }: { met: boolean }) {
  return <span className={`vw-crit t-chip ${met ? 'vw-crit--met' : 'vw-crit--not'}`}>{met ? 'MET' : 'NOT MET'}</span>
}

function CandidateTable({ rows, baselines, unit }: { rows: Row[]; baselines: Baseline[]; unit: string }) {
  return (
    <div className="vw-scroll">
      <table className="vw-table sc-table">
        <caption className="t-caption">
          Ratio is the model's error divided by the error of the best single-tag line (B1); under 1 is better. Brackets are 95% intervals. Coverage is the share of test rows inside the 90% interval.
        </caption>
        <thead>
          <tr>
            <th scope="col" className="t-heading-md">Candidate</th>
            <th scope="col" className="t-heading-md">Inputs</th>
            <th scope="col" className="t-heading-md vw-num">RMSE ({unit})</th>
            <th scope="col" className="t-heading-md vw-num">R²</th>
            <th scope="col" className="t-heading-md">Ratio to B1</th>
            <th scope="col" className="t-heading-md">Interval coverage</th>
            <th scope="col" className="t-heading-md vw-num">Outside input range</th>
            <th scope="col" className="t-heading-md">Accuracy criterion</th>
            <th scope="col" className="t-heading-md">Interval criterion</th>
          </tr>
        </thead>
        <tbody>
          {rows.map((row) => (
            <tr key={row.key} className={row.passes ? 'sc-pass' : undefined}>
              <th scope="row" className="t-value-sm">{row.tier} · {row.model}{row.passes ? <span className="t-chip sc-passmark"> passes both</span> : null}</th>
              <td className="t-tag">{row.inputs.join(', ')}</td>
              <td className="t-value-sm vw-num">{fmt(row.rmse, 3)}</td>
              <td className="t-value-sm vw-num">{fmt(row.r2, 3)}</td>
              <td className="t-value-sm">{row.ratio.map(([label, iv]) => <div key={label}>{label}: {interval(iv, 3)}</div>)}</td>
              <td className="t-value-sm">{row.coverage.map(([label, iv]) => <div key={label}>{label}: {interval(iv, 0, true)}</div>)}</td>
              <td className="t-value-sm vw-num">{percent(row.notReady, 1)}</td>
              <td><Criterion met={row.s1} /></td>
              <td><Criterion met={row.s2} /></td>
            </tr>
          ))}
        </tbody>
        <tfoot>
          {baselines.map((b) => (
            <tr key={`${b.tier}-${b.baseline}`}>
              <th scope="row" className="t-value-sm">{b.tier} · {b.baseline}</th>
              <td className="t-tag">{b.baseline === 'B1' ? (b.input ?? '') : 'mean of the fitting rows'}</td>
              <td className="t-value-sm vw-num">{fmt(b.rmse ?? b.rmse_mwh, 3)}</td>
              <td className="t-value-sm vw-num">{fmt(b.r2, 3)}</td>
              <td colSpan={5} className="t-caption">{b.baseline === 'B1' ? 'baseline: the best single-tag line' : 'baseline: a constant'}</td>
            </tr>
          ))}
        </tfoot>
      </table>
    </div>
  )
}

const unit1Rows = (sensor: Unit1Sensor): Row[] =>
  sensor.candidates.map((c) => ({
    key: `${c.tier}-${c.model}`, tier: c.tier, model: c.model, inputs: c.inputs, rmse: c.rmse, unit: sensor.unit ?? '', r2: c.r2,
    ratio: Object.entries(c.ratio_vs_b1), coverage: Object.entries(c.interval_coverage), notReady: c.not_ready_share, s1: c.S1_accuracy, s2: c.S2_interval, passes: c.passes,
  }))

function Provenance({ contract, protocol }: { contract: Contract; protocol: { file: string | null; sha256: string | null; declared_utc: string | null; note: string } }) {
  const lineage = contract.lineage
  const text = (key: string) => (typeof lineage[key] === 'string' ? (lineage[key] as string) : null)
  return (
    <dl className="vw-strip">
      <div><dt className="t-chip">Run</dt><dd><OriginChip origin="DERIVED" href={lineageHref(contract.run_id)} /> <a className="vw-link t-value-sm" href={lineageHref(contract.run_id)}>{contract.run_id}</a></dd></div>
      <div><dt className="t-chip">Created</dt><dd className="t-value-sm">{utcStamp(text('created_utc')) ?? '—'}</dd></div>
      <div><dt className="t-chip">Code commit</dt><dd className="t-value-sm">{shortHash(text('code_git_head'), 10) ?? '—'}</dd></div>
      <div><dt className="t-chip">Protocol</dt><dd className="t-value-sm" title={protocol.note}>{protocol.file ?? '—'} · {shortHash(protocol.sha256, 10) ?? '—'}</dd></div>
      <div><dt className="t-chip">Data</dt><dd className="t-value-sm">{shortHash(text('data_sha256'), 10) ?? '—'}</dd></div>
    </dl>
  )
}

function Unit1({ card }: { card: Unit1Card }) {
  return (
    <>
      <p className="t-body-md sc-scope">{card.scope}</p>
      <Provenance contract={card.contract} protocol={card.protocol} />
      <p className="t-heading-md sc-noestimate">{card.estimate_available ? 'An estimate is available.' : 'No estimate is computed.'} <span className="t-body-sm">{card.reason}</span></p>
      <QualityFlags quality={card.contract.quality} />
      {card.sensors.map((sensor) => (
        <Section
          key={sensor.sensor}
          title={`${sensor.title}`}
          aside={<><OriginChip origin="DERIVED" /><ReadinessChip ready={sensor.readiness === 'READY'} /></>}
        >
          <p className="t-body-sm">
            Target tag <span className="t-tag">{sensor.target}</span> · {sensor.unit ?? 'no unit'} · {sensor.n_candidates} candidates · fitted on {sensor.n_fit} rows, calibrated on {sensor.n_calibration}, tested on {sensor.n_test}.
            {sensor.passing.length > 0 ? <> Passes both declared criteria: <strong className="t-value-sm">{sensor.passing.join(', ')}</strong>.</> : <> No candidate passes both declared criteria.</>}
          </p>
          {sensor.readiness === 'READY' ? (
            <p className="sc-caveat t-body-sm" role="note">
              READY here is the declared rule applied as written, among {card.summary.candidates} candidates tried on one week of data. It is a consistency check between tags at the same instant. Read the limits below before relying on it.
            </p>
          ) : null}
          {sensor.readiness === 'READY' ? (
            <QualityFlags quality={card.contract.quality} />
          ) : null}
          <CandidateTable rows={unit1Rows(sensor)} baselines={sensor.baselines} unit={sensor.unit ?? ''} />
        </Section>
      ))}
      <Section title="Limits">
        <ul className="vw-list">{card.limits.map((limit) => <li key={limit} className="t-body-md">{limit}</li>)}</ul>
      </Section>
    </>
  )
}

function Unit2({ card }: { card: Unit2Card }) {
  const rows: Row[] = card.candidates.map((c) => ({
    key: `${c.tier}-${c.model}`, tier: c.tier, model: c.model, inputs: c.inputs, rmse: c.rmse_mwh, unit: 'MWh', r2: c.r2,
    ratio: Object.entries(c.ratio_vs_b1), coverage: [[card.design.test_label, c.interval_coverage]], notReady: c.not_ready_share, s1: c.S1_accuracy, s2: c.S2_interval, passes: c.passes,
  }))
  return (
    <>
      <Provenance contract={card.contract} protocol={card.protocol} />
      <p className="t-heading-md sc-noestimate">{card.estimate_available ? 'An estimate is available.' : 'No estimate is computed.'} <span className="t-body-sm">{card.reason}</span></p>
      <QualityFlags quality={card.contract.quality} />
      <Section title="Turbine energy yield" aside={<><OriginChip origin="DERIVED" /><ReadinessChip ready={card.readiness === 'READY'} /></>}>
        <p className="t-body-sm">Fitted on {card.design.n_fit} rows, calibrated on {card.design.n_calibration}, tested on {card.design.n_test} ({card.design.test_label}). Rows carry no clock.</p>
        <CandidateTable rows={rows} baselines={card.baselines} unit="MWh" />
      </Section>
      <Section title="Limits">
        <ul className="vw-list">{card.limits.map((limit) => <li key={limit} className="t-body-md">{limit}</li>)}</ul>
      </Section>
    </>
  )
}

export function SensorCards({ unit }: { unit: string | null }) {
  const second = unit === 'unit2'
  const unit1 = useResource<Unit1Card>(second ? null : '/virtual-sensors/unit1', POLL_SLOW_MS)
  const unit2 = useResource<Unit2Card>(second ? '/virtual-sensors/unit2-tey' : null, POLL_SLOW_MS)
  const active = second ? unit2 : unit1
  const card1 = dataOf(unit1)
  const card2 = dataOf(unit2)

  return (
    <div className="sc">
      <FailedRoutes routes={[[second ? '/virtual-sensors/unit2-tey' : '/virtual-sensors/unit1', active]]} />
      <Sheet
        title="Sensor cards"
        meta={
          <div className="vw-meta">
            <SourceBadge source="layer2" />
            <nav className="ds-toggle vw-tabs" aria-label="Unit">
              <a className={second ? '' : 'is-on'} aria-current={second ? undefined : 'page'} href={hrefOf('sensor-cards', 'unit1')}>Unit 1</a>
              <a className={second ? 'is-on' : ''} aria-current={second ? 'page' : undefined} href={hrefOf('sensor-cards', 'unit2')}>Unit 2</a>
            </nav>
          </div>
        }
      >
        <p className="t-heading-md sc-unit">
          {second ? 'Unit 2 gas turbine, a different unit from the 600 MW plant' : 'Unit 1, 600 MW coal-fired unit, one week of data'}
        </p>
        {active.status === 'ok' ? null : active.status === 'loading' ? <p className="t-caption vw-loading" role="status">Loading the card…</p> : active.status === 'error' ? <NotConnected reason="the card did not arrive" /> : null}
        {card1 ? <Unit1 card={card1} /> : null}
        {card2 ? <Unit2 card={card2} /> : null}
      </Sheet>
    </div>
  )
}
