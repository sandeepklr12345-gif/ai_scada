import { dataOf } from '../api/client'
import { POLL_LOG_MS, useSim } from './client'
import type { SimLayers } from './client'

/* The simulated plant at the base and the three AI layers on top of it, drawn as a stack: each layer reads the ones
   under it, and none of them sends anything to the plant. */

const READY = new Set(['ready', 'RUNNING'])
const sentence = (text: string) => text.charAt(0).toUpperCase() + text.slice(1)

export function AiLayers({ here }: { here: string }) {
  const resource = useSim<SimLayers>('ai', POLL_LOG_MS)
  const layers = dataOf(resource)?.layers
  if (!layers) return <p className="t-caption vw-loading" role="status">{resource.status === 'error' ? `AI layers: ${resource.message}` : 'Loading the AI layers…'}</p>
  return (
    <ol className="sim-layers" aria-label="AI layers on the simulated plant, top to bottom">
      {[...layers].reverse().map((layer) => {
        const ready = READY.has(layer.status)
        const name = layer.page && layer.page !== here ? <a className="vw-link" href={`#/${layer.page}`}>{layer.name}</a> : layer.name
        return (
          <li key={layer.layer} className={`sim-layer${layer.layer === 0 ? ' sim-layer--base' : ''}${layer.page === here ? ' sim-layer--here' : ''}`}>
            <span className="sim-layer-no t-chip">{layer.layer === 0 ? 'Base' : `Layer ${layer.layer}`}</span>
            <strong className="t-heading-md">{name}</strong>
            <span className={`sim-layer-state t-chip${ready ? '' : ' sim-layer-state--wait'}`}>{ready ? 'READY' : layer.layer === 0 ? layer.status : 'NOT READY'}</span>
            <span className="t-body-sm sim-layer-detail">
              {layer.reads ? <>Reads {layer.reads}. </> : null}
              {layer.detail}
              {!ready && layer.layer !== 0 ? <> <em>{sentence(layer.status)}.</em></> : null}
            </span>
          </li>
        )
      })}
    </ol>
  )
}
