import type { ReactNode } from 'react'
import type { Resource } from '../api/client'
import type { Contract, DecisionEventRow } from '../api/types'
import { NotConnected, QualityBadge, SeverityBadge } from '../design/components'
import { flagText } from '../app/flags'
import { lineageHref } from '../app/route'

/** A row of data-quality badges, one per flag of `contract.quality`, in plain language. */
export function QualityFlags({ quality, only }: { quality: readonly string[]; only?: (flag: string) => boolean }) {
  const flags = only ? quality.filter(only) : quality
  if (flags.length === 0) return null
  return (
    <ul className="vw-flags" aria-label="Data-quality flags">
      {flags.map((flag) => (
        <li key={flag} title={flag}><QualityBadge>{flagText(flag)}</QualityBadge></li>
      ))}
    </ul>
  )
}

/** What a view shows in place of data that did not arrive: nothing invented, the reason from the request. */
export function Unavailable({ resource, what }: { resource: Resource<unknown>; what: string }) {
  if (resource.status === 'ok') return null
  if (resource.status === 'error') return <NotConnected reason={`${what}: the API answered "${resource.message}"`} />
  return <p className="t-caption vw-loading" role="status">{resource.status === 'loading' ? `Loading ${what}…` : `${what}: not requested`}</p>
}

/** One line per route that failed, so a missing value on the page can be traced to the request behind it. */
export function FailedRoutes({ routes }: { routes: [string, Resource<unknown>][] }) {
  const failed = routes.filter(([, resource]) => resource.status === 'error')
  if (failed.length === 0) return null
  return (
    <ul className="vw-failed" role="status" aria-label="Requests that failed">
      {failed.map(([path, resource]) => (
        <li key={path}><NotConnected compact reason={`${path} ${resource.status === 'error' ? resource.message : ''}`} /></li>
      ))}
    </ul>
  )
}

/** A label with a value on the right, and under the label the raw tag names the value was read from. */
export function TagRow({ label, value, unit, tags, reason }: { label: string; value: string | null; unit?: string; tags?: readonly string[]; reason?: string }) {
  return (
    <div className="ds-irow">
      <dt className="t-body-sm">
        <span>
          {label}
          {tags && tags.length > 0 ? <small className="t-tag vw-tagname">{tags.join(' + ')}</small> : null}
        </span>
      </dt>
      <dd>
        {value === null ? (
          <NotConnected compact reason={reason} />
        ) : (
          <>
            <span className="t-value-md">{value}</span>
            {unit ? <span className="t-caption"> {unit}</span> : null}
          </>
        )}
      </dd>
    </div>
  )
}

export function DerivedLink({ contract }: { contract: Contract | undefined }) {
  return contract?.run_id ? (
    <a className="vw-link t-value-sm" href={lineageHref(contract.run_id)} title="Open this run in Lineage">{contract.run_id}</a>
  ) : null
}

export function LevelCount({ rows }: { rows: readonly DecisionEventRow[] }) {
  const count = (name: string) => rows.filter((row) => row.decision.level === name).length
  return (
    <p className="t-body-sm vw-count">
      <strong className="t-value-md">{rows.length}</strong> stored events in this list: <SeverityBadge level={2} /> {count('LEVEL_2')} · <SeverityBadge level={3} /> {count('LEVEL_3')}
    </p>
  )
}

export function Section({ title, aside, children }: { title: string; aside?: ReactNode; children: ReactNode }) {
  return (
    <section className="vw-section" aria-label={title}>
      <header>
        <h3 className="t-heading-md">{title}</h3>
        {aside ? <div className="vw-aside">{aside}</div> : null}
      </header>
      {children}
    </section>
  )
}
