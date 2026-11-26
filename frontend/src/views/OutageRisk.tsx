import { useState } from 'react'
import { POLL_SLOW_MS, dataOf, useResource } from '../api/client'
import type { OutageRobustness, OutageUnits } from '../api/types'
import { NotConnected, OriginChip, Sheet, SourceBadge } from '../design/components'
import { fmt, percent, signed } from '../app/format'
import { lineageHref } from '../app/route'
import { FailedRoutes, Section } from './shared'
import './views.css'

const range = (ci: [number, number] | null | undefined): string | null => (ci ? `${signed(ci[0], 3)} to ${signed(ci[1], 3)}` : null)

export function OutageRisk() {
  const units = useResource<OutageUnits>('/outage-risk/units?limit=50', POLL_SLOW_MS)
  const robustness = useResource<OutageRobustness>('/outage-risk/robustness', POLL_SLOW_MS)
  const unitData = dataOf(units)
  const robust = dataOf(robustness)
  const primary = robust?.primary_rolling_windows ?? null
  const envelope = unitData ?? robust
  const snapshot = envelope?.snapshot_ts?.slice(0, 10) ?? null
  const delta = primary && primary.auc.M1 !== undefined && primary.auc.B1 !== undefined ? primary.auc.M1 - primary.auc.B1 : null
  const runLink = lineageHref(envelope?.run_id)
  const [all, setAll] = useState(false)
  const ranked = unitData ? [...unitData.units].sort((a, b) => a.rank_30d - b.rank_30d) : []

  return (
    <div className="out">
      <FailedRoutes routes={[['/outage-risk/units', units], ['/outage-risk/robustness', robustness]]} />
      <Sheet title="Outage risk" meta={<SourceBadge source="elia" />}>
        <p className="t-caption">Elia (Belgium) fleet · snapshot {snapshot ?? 'not received'}</p>
        <Section title="Does the model beat each unit's own past rate?" aside={<OriginChip origin="DERIVED" href={runLink} />}>
          {primary ? (
            <>
              <p className={`out-verdict t-heading-lg ${primary.evidence_of_gain ? 'out-verdict--yes' : 'out-verdict--no'}`}>
                {primary.evidence_of_gain ? 'Gain demonstrated: the interval excludes zero.' : 'No demonstrated gain over the per-unit rate.'}
              </p>
              <dl className="out-figures">
                <div className="ds-irow"><dt className="t-body-sm">AUC change vs per-unit rate</dt><dd><span className="t-value-md">{signed(delta, 3)}</span> <span className="t-caption">95% CI {range(primary.delta_auc_m1_vs_b1_ci95) ?? 'not stated'}</span></dd></div>
                <div className="ds-irow"><dt className="t-body-sm">Brier skill vs per-unit rate</dt><dd><span className="t-value-md">{signed(primary.brier_skill_m1_vs_b1, 3)}</span> <span className="t-caption">95% CI {range(primary.brier_skill_m1_vs_b1_ci95) ?? 'not stated'}</span></dd></div>
                <div className="ds-irow"><dt className="t-body-sm">Windows where the model wins</dt><dd><span className="t-value-md">{primary.windows_m1_beats_b1} of {primary.n_windows}</span></dd></div>
              </dl>
            </>
          ) : (
            <NotConnected reason={robustness.status === 'error' ? `robustness: ${robustness.message}` : 'robustness result is loading'} />
          )}
        </Section>

        <Section title="Unit ranking" aside={<OriginChip origin="DERIVED" href={runLink} />}>
          {unitData ? (
            <>
              <div className="vw-scroll">
                <table className="vw-table">
                  <thead>
                    <tr>
                      <th scope="col" className="t-heading-md vw-num">Rank, 30 days</th>
                      <th scope="col" className="t-heading-md">Unit</th>
                      <th scope="col" className="t-heading-md">Fuel</th>
                      <th scope="col" className="t-heading-md vw-num">Risk, 7 days</th>
                      <th scope="col" className="t-heading-md vw-num">Risk, 30 days</th>
                      <th scope="col" className="t-heading-md vw-num">Forced, last 30 days</th>
                    </tr>
                  </thead>
                  <tbody>
                    {(all ? ranked : ranked.slice(0, 10)).map((unit) => (
                      <tr key={unit.unit_id}>
                        <td className="t-value-md vw-num">{unit.rank_30d}</td>
                        <th scope="row"><span className="t-body-md">{unit.unit_name}</span> <span className="t-tag">{unit.unit_id}</span></th>
                        <td className="t-value-sm">{unit.fuel}</td>
                        <td className="t-value-sm vw-num">{percent(unit.p_7d, 0)}</td>
                        <td className="t-value-sm vw-num">{percent(unit.p_30d, 0)}</td>
                        <td className="t-value-sm vw-num">{fmt(unit.n_forced_30d, 0)}</td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>
              {ranked.length > 10 ? <p className="t-body-sm vw-note"><button type="button" className="vw-more t-chip" onClick={() => setAll(!all)}>{all ? 'Top 10 only' : `Show all ${ranked.length}`}</button></p> : null}
            </>
          ) : (
            <NotConnected reason={units.status === 'error' ? `units: ${units.message}` : 'unit ranking is loading'} />
          )}
        </Section>

        <Section title="Does it time failures within a unit?" aside={<OriginChip origin="DERIVED" href={runLink} />}>
          {robust?.by_unit_type_pooled && robust.by_unit_type_pooled.length > 0 ? (
            <>
              <p className="t-caption">0.5 is chance.</p>
              <div className="vw-scroll">
                <table className="vw-table">
                  <thead>
                    <tr>
                      <th scope="col" className="t-heading-md">Unit type</th>
                      <th scope="col" className="t-heading-md vw-num">Units</th>
                      <th scope="col" className="t-heading-md vw-num">AUC across units, model</th>
                      <th scope="col" className="t-heading-md vw-num">Within a unit, model</th>
                      <th scope="col" className="t-heading-md vw-num">Within a unit, per-unit rate</th>
                    </tr>
                  </thead>
                  <tbody>
                    {robust.by_unit_type_pooled.filter((row) => row.status === 'ok').map((row) => (
                      <tr key={row.fuel}>
                        <th scope="row" className="t-value-sm">{row.fuel}</th>
                        <td className="t-value-sm vw-num">{row.n_units}</td>
                        <td className="t-value-sm vw-num">{fmt(row.auc?.M1, 3)}</td>
                        <td className="t-value-sm vw-num">{fmt(row.within_unit_auc_M1_mean, 3)}</td>
                        <td className="t-value-sm vw-num">{fmt(row.within_unit_auc_B1_mean, 3)}</td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>
            </>
          ) : (
            <NotConnected reason={robustness.status === 'error' ? `robustness: ${robustness.message}` : 'no unit-type result received'} />
          )}
        </Section>

      </Sheet>
    </div>
  )
}
