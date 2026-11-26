import { useState } from 'react'
import { POLL_SLOW_MS, dataOf, useResource } from '../api/client'
import type { Claim, LineageClaims, LineageRunDetail, LineageRuns } from '../api/types'
import { NotConnected, OriginChip, Sheet } from '../design/components'
import { hashText, shortHash, utcStamp } from '../app/format'
import { hrefOf, lineageHref } from '../app/route'
import { FailedRoutes, Section } from './shared'
import './views.css'

const words = (status: string): string => status.replace(/_/g, ' ')

/** The register as a table. `full` adds the evidence and next action, which only the Details page shows. */
export function ClaimList({ claims, full = false }: { claims: readonly Claim[]; full?: boolean }) {
  return (
    <div className="vw-scroll">
      <table className="vw-table ln-claims">
        <thead>
          <tr>
            <th scope="col" className="t-heading-md">Claim</th>
            <th scope="col" className="t-heading-md">Status</th>
            <th scope="col" className="t-heading-md">What it says</th>
            <th scope="col" className="t-heading-md">Run</th>
            {full ? <th scope="col" className="t-heading-md">Evidence</th> : null}
            {full ? <th scope="col" className="t-heading-md">Next action</th> : null}
          </tr>
        </thead>
        <tbody>
          {claims.map((claim) => (
            <tr key={claim.claim_id}>
              <th scope="row" className="t-value-sm">{claim.claim_id}</th>
              <td><OriginChip origin="STATUS" /> <span className="t-value-sm">{words(claim.status)}</span></td>
              <td className="t-body-sm">{claim.claim}</td>
              <td className="t-value-sm">{claim.run_id ? claim.run_id.split(/[;,\s]+/).filter(Boolean).map((id) => <div key={id}><a className="vw-link" href={lineageHref(id)}>{id}</a></div>) : '—'}</td>
              {full ? <td className="t-body-sm">{claim.evidence}</td> : null}
              {full ? <td className="t-body-sm">{claim.next_action}</td> : null}
            </tr>
          ))}
        </tbody>
      </table>
    </div>
  )
}

function RunDetail({ runId }: { runId: string }) {
  const detail = useResource<LineageRunDetail>(`/lineage/runs/${encodeURIComponent(runId)}`, POLL_SLOW_MS)
  const data = dataOf(detail)
  return (
    <Section title={`Run ${runId}`} aside={<a className="vw-link t-body-sm" href={hrefOf('lineage')}>All runs</a>}>
      {detail.status === 'error' ? (
        <NotConnected reason={detail.message === 'HTTP 404' ? 'no report records this run id' : `run: ${detail.message}`} />
      ) : data === null ? (
        <p className="t-caption vw-loading" role="status">Loading the run…</p>
      ) : (
        <>
          <dl className="vw-strip ln-run">
            <div><dt className="t-chip">Report</dt><dd className="t-value-sm">{data.run.report_file}</dd></div>
            <div><dt className="t-chip">Area</dt><dd className="t-value-sm">{data.run.area}</dd></div>
            <div><dt className="t-chip">Created</dt><dd className="t-value-sm">{utcStamp(data.run.created_utc) ?? '—'}</dd></div>
            <div><dt className="t-chip">Code commit</dt><dd className="t-value-sm">{shortHash(data.run.code_git_head, 10) ?? '—'} · {data.run.code_git_branch ?? 'no branch recorded'}</dd></div>
            <div><dt className="t-chip">Settings hash</dt><dd className="t-value-sm">{shortHash(data.run.protocol_sha256, 12) ?? '—'}</dd></div>
            <div>
              <dt className="t-chip">Data hash</dt>
              <dd className="t-value-sm">
                {typeof data.run.data_sha256 === 'object' && data.run.data_sha256 !== null
                  ? Object.entries(data.run.data_sha256).map(([file, hash]) => <div key={file}>{file} · {hash.slice(0, 12)}</div>)
                  : (hashText(data.run.data_sha256, 12) ?? '—')}
              </dd>
            </div>
          </dl>
          {data.run.scope ? <p className="t-body-sm">{data.run.scope}</p> : null}
          {!data.claims_register_available ? (
            <NotConnected reason="the claims register file is not present" />
          ) : data.claims.length === 0 ? (
            <p className="t-body-md vw-note">No claim in the register cites this run.</p>
          ) : (
            <>
              <p className="t-body-sm">{data.claims.length} claims cite this run: {Object.entries(data.claims_by_status).map(([status, n]) => `${words(status)} ${n}`).join(' · ')}.</p>
              <ClaimList claims={data.claims} />
            </>
          )}
        </>
      )}
    </Section>
  )
}

export function Lineage({ runId }: { runId: string | null }) {
  const runs = useResource<LineageRuns>('/lineage/runs?limit=500', POLL_SLOW_MS)
  const claims = useResource<LineageClaims>(runId ? null : '/lineage/claims?limit=500', POLL_SLOW_MS)
  const [status, setStatus] = useState('all')
  const runData = dataOf(runs)
  const claimData = dataOf(claims)
  const shown = claimData ? claimData.claims.filter((claim) => status === 'all' || claim.status === status) : []

  return (
    <div className="ln">
      <FailedRoutes routes={[['/lineage/runs', runs], ['/lineage/claims', claims]]} />
      <Sheet title="Lineage" meta={<OriginChip origin="CONTEXT" />}>
        {runId ? <RunDetail runId={runId} /> : null}

        <Section title="Runs, newest first" aside={runData ? <><OriginChip origin="CONTEXT" /><span className="t-caption">{runData.n_runs} runs</span></> : null}>
          {runData ? (
            <div className="vw-scroll">
              <table className="vw-table">
                <thead>
                  <tr>
                    <th scope="col" className="t-heading-md">Created</th>
                    <th scope="col" className="t-heading-md">Run</th>
                    <th scope="col" className="t-heading-md">Area</th>
                    <th scope="col" className="t-heading-md">Report</th>
                    <th scope="col" className="t-heading-md">Code commit</th>
                    <th scope="col" className="t-heading-md">Data hash</th>
                    <th scope="col" className="t-heading-md vw-num">Claims citing it</th>
                  </tr>
                </thead>
                <tbody>
                  {runData.runs.map((run) => (
                    <tr key={run.run_id} className={run.run_id === runId ? 'ln-current' : undefined}>
                      <td className="t-value-sm">{utcStamp(run.created_utc) ?? '—'}</td>
                      <th scope="row"><a className="vw-link t-value-sm" href={lineageHref(run.run_id)} aria-current={run.run_id === runId ? 'true' : undefined}>{run.run_id}</a></th>
                      <td className="t-value-sm">{run.area}</td>
                      <td className="t-tag">{run.report_file}</td>
                      <td className="t-value-sm">{shortHash(run.code_git_head, 10) ?? '—'}</td>
                      <td className="t-value-sm">{hashText(run.data_sha256, 10) ?? '—'}</td>
                      <td className="t-value-sm vw-num">{run.n_claims ?? 0}</td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          ) : (
            <NotConnected reason={runs.status === 'error' ? `runs: ${runs.message}` : 'runs are loading'} />
          )}
        </Section>

        {runId ? null : (
          <Section
            title="Claims register"
            aside={
              claimData ? (
                <label className="vw-search t-body-sm">
                  <span>Status</span>
                  <select value={status} onChange={(event) => setStatus(event.target.value)}>
                    <option value="all">All ({claimData.n_claims})</option>
                    {Object.entries(claimData.by_status).map(([name, n]) => <option key={name} value={name}>{words(name)} ({n})</option>)}
                  </select>
                </label>
              ) : null
            }
          >
            {claimData ? (
              <>
                <p className="t-caption">{shown.length} of {claimData.n_claims} claims. <a className="vw-link" href="#/details">Evidence for each is in Details.</a></p>
                <ClaimList claims={shown} />
              </>
            ) : (
              <NotConnected reason={claims.status === 'error' ? `claims: ${claims.message}` : 'claims are loading'} />
            )}
          </Section>
        )}
      </Sheet>
    </div>
  )
}
