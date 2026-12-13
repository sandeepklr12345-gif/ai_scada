import { stateLabel } from '../design/stateLabel'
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
  if (!layers) return <p className="dx-small vw-loading" role="status">{resource.status === 'error' ? `AI layers: ${resource.message}` : 'Loading the AI layers…'}</p>
  return (
    <ol className="sim-layers" aria-label="AI layers on the simulated plant, top to bottom">
      {[...layers].reverse().map((layer) => {
        const ready = READY.has(layer.status)
        const name = layer.page && layer.page !== here ? <a className="vw-link" href={`#/${layer.page}`}>{layer.name}</a> : layer.name
        return (
          <li key={layer.layer} className={`sim-layer${layer.layer === 0 ? ' sim-layer--base' : ''}${layer.page === here ? ' sim-layer--here' : ''}`}>
            <span className="sim-layer-no dx-small">{layer.layer === 0 ? 'Base' : `Layer ${layer.layer}`}</span>
            <strong className="dx-h3">{name}</strong>
            <span className={`sim-layer-state dx-small${ready ? '' : ' sim-layer-state--wait'}`}>{ready ? 'Ready' : layer.layer === 0 ? stateLabel(layer.status) : 'Not ready'}</span>
            <span className="dx-small sim-layer-detail">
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
