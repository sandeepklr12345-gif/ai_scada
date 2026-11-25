import { useMemo, useState } from 'react'
import { OriginChip } from '../design/components'
import type { FeatureIndex } from './plantData'
import { fmt } from '../app/format'

/** Every tag of the latest replay row with its value, searchable. Unused tags of the plant views are here too. */
export function TagBrowser({ features, time, storedPower }: { features: FeatureIndex; time: string | null; storedPower: { value: number; time: string; gap: string } | null }) {
  const [query, setQuery] = useState('')
  const rows = useMemo(() => {
    const needle = query.trim().toLowerCase()
    return [...features.values()].filter((hit) => hit.name.toLowerCase().includes(needle))
  }, [features, query])

  return (
    <details className="vw-details">
      <summary className="t-heading-md">All tags in the latest replay row ({features.size})</summary>
      {features.size === 0 ? (
        <p className="t-body-sm vw-note">No replay row received, so there are no tags to list.</p>
      ) : (
        <>
          <label className="vw-search t-body-sm">
            <span>Filter tags</span>
            <input type="search" value={query} onChange={(event) => setQuery(event.target.value)} placeholder="for example feedwater" />
          </label>
          {storedPower !== null ? (
            <p className="t-caption vw-note">
              Power output here is from this row ({time ?? 'time not available'}). The stored measurement beside the plant picture, {fmt(storedPower.value)} MW, is from {storedPower.time}, {storedPower.gap} than this row. Both are measured.
            </p>
          ) : null}
          <div className="vw-scroll">
            <table className="vw-table">
              <caption className="t-caption">{rows.length} of {features.size} tags · replay time {time ?? 'not available'}</caption>
              <thead>
                <tr>
                  <th scope="col" className="t-heading-md">Tag (as the API names it)</th>
                  <th scope="col" className="t-heading-md vw-num">Value <OriginChip origin="MEASURED" /></th>
                </tr>
              </thead>
              <tbody>
                {rows.map((hit) => (
                  <tr key={hit.name}>
                    <th scope="row" className="t-tag">{hit.name}</th>
                    <td className="t-value-sm vw-num">{fmt(hit.value, 3)}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        </>
      )}
    </details>
  )
}
