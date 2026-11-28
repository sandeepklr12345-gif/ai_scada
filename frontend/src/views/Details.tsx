import { useMemo } from 'react'
import type { ReactNode } from 'react'
import { POLL_SLOW_MS, dataOf, useResource } from '../api/client'
import type { Banner, DecisionHistory, LineageClaims, ModelCatalog, OutageRobustness, OutageUnits, Predictions, RawSnapshot, Unit1Card, Unit2Card } from '../api/types'
import { NotConnected, Sheet, SeverityBadge } from '../design/components'
import { replayTime, utcStamp } from '../app/format'
import { ASKS } from './levels'
import { ClaimList } from './Lineage'
import { Provenance } from './SensorCards'
import { TagBrowser } from './TagBrowser'
import { indexFeatures } from './plantData'
import { QualityFlags, Section } from './shared'
import './views.css'

/* The background each Research page leaves out so it stays short for a walkthrough: caveats, data-quality flags,
   provenance, licences and the full claims register. Open it only when a question needs the depth. */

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

export function Details() {
  const banner = useResource<Banner>('/contract/banner', POLL_SLOW_MS)
  const raw = useResource<RawSnapshot>('/runtime/raw', POLL_SLOW_MS)
  const models = useResource<ModelCatalog>('/models', POLL_SLOW_MS)
  const forecasts = useResource<Predictions>('/predictions/latest', POLL_SLOW_MS)
  const decisions = useResource<DecisionHistory>('/decision/history', POLL_SLOW_MS)
  const unit1 = useResource<Unit1Card>('/virtual-sensors/unit1', POLL_SLOW_MS)
  const unit2 = useResource<Unit2Card>('/virtual-sensors/unit2-tey', POLL_SLOW_MS)
  const units = useResource<OutageUnits>('/outage-risk/units?limit=1', POLL_SLOW_MS)
  const robustness = useResource<OutageRobustness>('/outage-risk/robustness', POLL_SLOW_MS)
  const claims = useResource<LineageClaims>('/lineage/claims?limit=500', POLL_SLOW_MS)

  const rawData = dataOf(raw)
  const features = useMemo(() => indexFeatures(rawData?.available ? rawData.features : undefined), [rawData])
  const model = dataOf(models)
  const card1 = dataOf(unit1)
  const card2 = dataOf(unit2)
  const unitData = dataOf(units)
  const robust = dataOf(robustness)
  const envelope = unitData ?? robust
  const primary = robust?.primary_rolling_windows ?? null
  const claimData = dataOf(claims)

  return (
    <div className="ln dt">
      <Sheet title="Details">
        <p className="t-body-sm vw-note">Background for questions. Each part matches one Research page.</p>

        <Section title="Data notice">
          <p className="t-body-sm">{banner.status === 'ok' ? banner.data.text : 'The replay banner text could not be loaded from the API.'}</p>
        </Section>

        <Group title="Plant overview" href="#/overview">
          <Notes items={[
            'Generator power is the stored measurement. The other readings come from the latest replay row, which can be a step apart, so its own power value can differ. Both are measured replay values.',
            'Reviewing a stored row: power, its quality, forecasts and decisions are of that row. Other tags are served only for the latest row, so they show as not connected.',
            <>Forecast model: {model?.forecasting?.model_family ?? 'not received'} · horizons {model?.forecasting?.horizons?.join(', ') ?? '—'}.</>,
            <>Decision engine: rules · {model?.decision_support?.levels?.join(', ') ?? '—'}. Anomaly detection is not offered (no 600 MW model).</>,
          ]} />
          <TagBrowser features={features} time={replayTime(rawData?.timestamp)} storedPower={null} />
        </Group>

        <Group title="Load forecast" href="#/forecast">
          <Notes items={[
            'One point is a stored two-minute step. The route returns at most 720.',
            'Held value: the last measured value at the forecast\'s issue time, held flat. It is the persistence baseline.',
            'Skill is against holding the last value, as the mean of the evaluation folds.',
            'No interval is served: the models have none.',
            'Other tags have a latest value only; no history is stored.',
          ]} />
          {forecasts.status === 'ok' ? <QualityFlags quality={forecasts.data.contract.quality} /> : null}
        </Group>

        <Group title="Alarms and decisions" href="#/alarms">
          <ul className="vw-levels">
            {Object.values(ASKS).map((ask) => (
              <li key={ask.level}><SeverityBadge level={ask.level} /><p className="t-body-sm">{ask.text}</p></li>
            ))}
          </ul>
          <Notes items={[
            'Stored decision events only. This API has no alarm list, tag, limit or acknowledgement, so nothing is called an active alarm.',
            'Time is the replay clock as stored. Level 1 events are never stored.',
            'Acknowledge, Approve, Reject and Override record a signed-in operator\'s answer in a local review log (POST /decision/reviews), once per decision. They reach no plant, controller or model.',
          ]} />
          {decisions.status === 'ok' ? <QualityFlags quality={decisions.data.contract.quality} /> : null}
        </Group>

        <Group title="Sensor cards" href="#/sensor-cards">
          <Notes items={[
            'Ratio is the model\'s error divided by the error of the best single-tag line (B1); under 1 is better. Brackets are 95% intervals.',
            'Coverage is the share of test rows inside the 90% interval.',
            'The page shows ratio and coverage on the whole test set. The declared criteria on Unit 1 also use each test half, which the run report holds.',
            'READY is the declared rule applied as written. On Unit 1 it is a consistency check between tags at the same instant, on one week of data.',
          ]} />
          {card1 ? (
            <>
              <h4 className="t-heading-md dt-sub">Unit 1</h4>
              <p className="t-body-sm">{card1.scope} {card1.reason}</p>
              <Provenance contract={card1.contract} protocol={card1.protocol} />
              <QualityFlags quality={card1.contract.quality} />
              <ul className="vw-list">{card1.limits.map((limit) => <li key={limit} className="t-body-sm">{limit}</li>)}</ul>
            </>
          ) : <NotConnected reason="Unit 1 card not received" />}
          {card2 ? (
            <>
              <h4 className="t-heading-md dt-sub">Unit 2</h4>
              <p className="t-body-sm">{card2.reason} Fitted on {card2.design.n_fit} rows, calibrated on {card2.design.n_calibration}, tested on {card2.design.n_test} ({card2.design.test_label}). Rows carry no clock.</p>
              <Provenance contract={card2.contract} protocol={card2.protocol} />
              <QualityFlags quality={card2.contract.quality} />
              <ul className="vw-list">{card2.limits.map((limit) => <li key={limit} className="t-body-sm">{limit}</li>)}</ul>
            </>
          ) : <NotConnected reason="Unit 2 card not received" />}
        </Group>

        <Group title="Outage risk" href="#/outage-risk">
          {envelope ? (
            <>
              <dl className="vw-strip">
                <div><dt className="t-chip">Run</dt><dd className="t-value-sm">{envelope.run_id}</dd></div>
                <div><dt className="t-chip">Report created</dt><dd className="t-value-sm">{utcStamp(envelope.created_utc) ?? '—'}</dd></div>
                <div><dt className="t-chip">Data matches the expected snapshot</dt><dd className="t-value-sm">{envelope.data_matches_expected_snapshot ? 'yes' : 'NO'}</dd></div>
                <div><dt className="t-chip">Scored as of</dt><dd className="t-value-sm">{utcStamp(unitData?.as_of_utc) ?? '—'}</dd></div>
              </dl>
              <Notes items={[
                ...(primary ? [<>Pooled: {primary.n_rows} unit-days, {primary.n_positive} positive, over {primary.n_windows} rolling windows.</>] : []),
                ...(primary?.evidence_rule ? [<>Rule: {primary.evidence_rule}</>] : []),
                ...(unitData?.note ? [unitData.note] : []),
                'Within-unit AUC orders one unit\'s own days: 0.5 is chance, so near or under 0.5 means it does not time failures within a unit.',
                <>Licence: {envelope.licence ?? 'not stated'} · Source: {envelope.attribution ?? 'not stated'}</>,
              ]} />
              <QualityFlags quality={envelope.contract.quality} />
            </>
          ) : <NotConnected reason="outage result not received" />}
        </Group>

        <Group title="Claims register, with evidence" href="#/lineage">
          {claimData ? <ClaimList claims={claimData.claims} full /> : <NotConnected reason={claims.status === 'error' ? `claims: ${claims.message}` : 'claims are loading'} />}
        </Group>
      </Sheet>
    </div>
  )
}
