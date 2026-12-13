import type { ReactNode } from 'react'
import './operator.css'

type Area = { title: string; children?: ReactNode }

export function Page({ title, meta, children }: Area & { meta?: ReactNode }) {
  return (
    <section className="dx-page" aria-label={title}>
      <header><h2 className="dx-h1">{title}</h2>{meta && <div className="dx-small">{meta}</div>}</header>
      {children}
    </section>
  )
}

export function Section({ title, aside, children }: Area & { aside?: ReactNode }) {
  return (
    <section className="dx-section" aria-label={title}>
      <header><h3 className="dx-h3">{title}</h3>{aside}</header>
      {children}
    </section>
  )
}

export function Missing({ reason }: { reason?: string; compact?: boolean }) {
  return <span className="dx-small dx-ink2">{reason || 'Unavailable'}</span>
}

export function ChartFrame({ title, unit, legend, connected, reason, children }: Area & {
  unit: string; legend?: ReactNode; connected: boolean; reason?: string
}) {
  return (
    <section className="dx-plot-frame" aria-label={title}>
      <header><h3 className="dx-h3">{title}</h3><span className="dx-small">{unit}</span></header>
      <div className="dx-plot-area">{connected ? children : <Missing reason={reason} />}</div>
      {legend && <footer className="dx-legend">{legend}</footer>}
    </section>
  )
}

export function GroupRows({ title, href, children }: Area & { href?: string }) {
  return (
    <section className="dx-group" aria-label={title}>
      <h3 className="dx-h3">{href ? <a className="dx-link" href={href}>{title}</a> : title}</h3>
      <dl>{children}</dl>
    </section>
  )
}

export function Reading({ label, value, unit, reason }: {
  label: string; value: string | null; unit?: string; reason?: string
}) {
  return (
    <div className="dx-reading">
      <dt>{label}</dt>
      <dd>{value === null ? <Missing reason={reason} /> : <>{value} {unit}</>}</dd>
    </div>
  )
}

export function Measurement({ label, value, unit, scale, ahead }: {
  label: string; value: string | null; unit: string; ahead?: ReactNode
  scale?: { min: string; max: string; fraction: number }
}) {
  if (value === null) return null
  return (
    <div className="dx-measurement">
      <h3 className="dx-small">{label}</h3>
      <span className="dx-value">{value}</span> <span className="dx-small">{unit}</span>
      {scale && Number.isFinite(scale.fraction) && (
        <div className="dx-meter" aria-label={`${label} range ${scale.min} to ${scale.max} ${unit}`} role="img"><span style={{ width: `${Math.max(0, Math.min(scale.fraction, 1)) * 100}%` }} /></div>
      )}
      {ahead}
    </div>
  )
}
