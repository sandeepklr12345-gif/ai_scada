import { readLayout } from '../app/layout'
import type { Quality } from '../components/plant/Resolution'
import { heat } from '../components/plant/layers'
import { Component, lazy, Suspense, useEffect, useRef, useState } from 'react'
import type { Markers } from '../sim/equipmentSignals'
import type { GridState } from '../sim/client'
import type { CameraHandle } from '../components/plant/focus'
import type { ReactNode, Ref } from 'react'
import type { EquipmentId, EquipmentSelection } from '../components/plant/equipment'
import { PLANT_LABELS } from '../components/plant/labels'
import { useReducedMotion } from './environment'
import './plant3d.css'

/* The scene and three.js load only when this view is opened: the rest of the dashboard does not pay for them. */
const ThermalPowerPlant = lazy(() => import('../components/plant/ThermalPowerPlant'))

/** A drawing error in the scene (no GPU, lost context, a failed chunk) must not blank the page: the parent falls back to the 2D drawing. */
export class SceneBoundary extends Component<{ onFail: (message: string) => void; children: ReactNode }, { failed: boolean }> {
  state = { failed: false }
  static getDerivedStateFromError() {
    return { failed: true }
  }
  componentDidCatch(error: unknown) {
    this.props.onFail(error instanceof Error ? error.message : 'unknown error')
  }
  render() {
    return this.state.failed ? null : this.props.children
  }
}

type Props = {
  thermal?: Record<string, number>
  risks?: Partial<Record<EquipmentId, string | null>>
  markers?: Markers
  cameraHandle?: Ref<CameraHandle>
  grid?: GridState
  gridFocus?: boolean
  caption?: string
  selection: EquipmentSelection
  onSelect: (selection: EquipmentSelection) => void
  onFail: (message: string) => void
}

export function Plant3D({ thermal, risks, markers, cameraHandle, grid, gridFocus, selection, onSelect, onFail,
  caption = 'Animation is illustrative, not measured.' }: Props) {
  const [quality, setQuality] = useState<Quality>('Auto')
  const [showcase, setShowcase] = useState(false)
  const [explorer, setExplorer] = useState(() => readLayout().mode === 'Explorer')
  useEffect(() => {
    const sync = (event: Event) => setExplorer((event as CustomEvent).detail === 'Explorer')
    window.addEventListener('plant-layout', sync)
    return () => window.removeEventListener('plant-layout', sync)
  }, [])
  const [layer, setLayer] = useState('Conditions')
  const still = useReducedMotion()
  const [hover, setHover] = useState<EquipmentId | null>(null)
  const labels = useRef<Array<HTMLElement | null>>([])
  // Closing the view releases its graphics context on purpose, which also reports "lost": only a loss while open is a failure.
  const [drawn, setDrawn] = useState(false)
  const open = useRef(true)
  useEffect(() => {
    open.current = true
    return () => {
      open.current = false
    }
  }, [])
  return (
    <div className="p3">
      {!gridFocus && <div className="p3-tools dx-small">
        {risks && <>
          <label>Overlay <select className="dx-btn" value={layer} onChange={event => setLayer(event.target.value)}>
            <option>Conditions</option><option>Temperature</option><option>Health</option>
          </select></label>
          {layer === 'Temperature' && <span>Simulated probes · 0 <i className="p3-scale" /> 100 <i className="p3-scale hot" /> 600 °C · clipped at ends</span>}
          {layer === 'Health' && <span>Estimated 30-day outage risk · — unavailable</span>}
        </>}
        <label>Quality <select className="dx-btn" value={quality} onChange={event => setQuality(event.target.value as Quality)}>
          <option>Auto</option><option>Low</option><option>High</option>
        </select></label>
        {explorer && quality !== 'Low' && <button type="button" className="dx-btn" aria-pressed={showcase}
          onClick={() => setShowcase(!showcase)}>{showcase ? 'Daylight' : 'Showcase'}</button>}
      </div>}
      <div className="p3-stage" role="img" aria-label={gridFocus
        ? 'Transmission towers, substation and three feeder groups. Readings follow in the tables.'
        : 'Three-dimensional illustration of the plant. To pick equipment from the keyboard, switch to the List view.'}>
        <SceneBoundary onFail={onFail}>
          <Suspense fallback={null}>
            <ThermalPowerPlant
              quality={quality}
              showcase={explorer && showcase && quality !== 'Low'}
              markers={markers}
              hover={hover}
              onHover={gridFocus ? undefined : setHover}
              cameraHandle={cameraHandle}
              grid={grid}
              gridFocus={gridFocus}
              selection={selection}
              onSelectionChange={(next) => {
                if (next) onSelect(next)
              }}
              still={still}
              onContextLost={() => {
                if (open.current) onFail('the graphics context was lost')
              }}
              onFirstFrame={() => setDrawn(true)}
              labels={labels}
            />
          </Suspense>
        </SceneBoundary>
        {drawn ? null : <p className="p3-loading t-caption" role="status">Preparing the 3D plant…</p>}
        <div className="p3-labels" aria-hidden="true">
          {!gridFocus && PLANT_LABELS.map(({ id, text, major }, index) => (
            <span key={id} className="p3-label t-chip" data-major={major} data-selected={selection.id === id}
              data-signal={markers?.[id]} data-hover={hover === id} ref={(node) => { labels.current[index] = node }}>
              {markers?.[id] && <strong>{markers[id]} · </strong>}{text}
              {layer === 'Temperature' && (() => {
                const probe = heat(id, thermal)
                return probe ? <b style={{ borderBottom: '4px solid ' + probe.color }}> · {probe.value.toFixed(1)} °C</b> : ' · —'
              })()}
              {layer === 'Health' && ' · ' + (risks?.[id] ?? '—')}
            </span>
          ))}
        </div>
      </div>
      {gridFocus ? (
        <div className="p3-legend t-caption">
          <strong>{caption}</strong>
          <span>Teal carries power. Amber shows overload. Grey marks idle lines.</span>
          <span>From back to front: industrial, residential, commercial. Drag to rotate.</span>
        </div>
      ) : (
        <div className="p3-legend t-caption">
          <strong className="t-chip">{caption}</strong>
          <span>Select equipment to see readings.</span>
          <span className="p3-key"><i className="p3-swatch p3-swatch--steam" />Steam</span>
          <span className="p3-key"><i className="p3-swatch p3-swatch--feedwater" />Feedwater</span>
          <span className="p3-key"><i className="p3-swatch p3-swatch--cooling" />Cooling water</span>
          <span>Drag to turn, right-drag to move, Ctrl or ⌘ with the wheel to zoom, click equipment to inspect it.{still ? ' Motion is off because the system asks for less.' : ''}</span>
        </div>
      )}
    </div>
  )
}
