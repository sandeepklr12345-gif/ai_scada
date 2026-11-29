import { useId, useState, type ReactNode } from 'react'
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

const INSPECTOR_KEY = 'ai-scada-inspector'

/** The equipment inspector at the right of a plant view, which the operator can fold away to give the plant the width.
    The choice is remembered. Picking another piece of equipment (`reveal` changes) opens it again. */
export function InspectorPanel({ reveal, children }: { reveal?: string; children: ReactNode }) {
  const id = useId()
  const [open, setOpen] = useState(() => {
    try {
      return window.localStorage.getItem(INSPECTOR_KEY) !== 'hidden'
    } catch {
      return true
    }
  })
  const [shown, setShown] = useState(reveal)
  if (reveal !== shown) {
    setShown(reveal)
    setOpen(true)
  }
  const toggle = () => {
    setOpen(!open)
    try {
      window.localStorage.setItem(INSPECTOR_KEY, open ? 'hidden' : 'shown')
    } catch {
      /* the page works without the remembered choice */
    }
  }
  return (
    <aside className={`ovw-inspector${open ? '' : ' is-hidden'}`} aria-label="Equipment inspector">
      <button type="button" className="ovw-inspector-toggle t-chip" aria-expanded={open} aria-controls={id} onClick={toggle} title={open ? 'Hide the inspector' : 'Show the inspector'}>
        <svg className="ds-glyph" viewBox="0 0 10 10" width="10" height="10" aria-hidden="true" focusable="false">
          <path d={open ? 'M3.5 1.5 7 5 3.5 8.5' : 'M6.5 1.5 3 5 6.5 8.5'} fill="none" stroke="currentColor" strokeWidth="1.5" />
        </svg>
        {open ? 'Hide' : 'Inspector'}
      </button>
      <div id={id} className="ovw-inspector-body" hidden={!open}>
        {children}
      </div>
    </aside>
  )
}
