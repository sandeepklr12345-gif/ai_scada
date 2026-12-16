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
class SceneBoundary extends Component<{ onFail: (message: string) => void; children: ReactNode }, { failed: boolean }> {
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
  markers?: Markers
  cameraHandle?: Ref<CameraHandle>
  grid?: GridState
  gridFocus?: boolean
  caption?: string
  selection: EquipmentSelection
  onSelect: (selection: EquipmentSelection) => void
  onFail: (message: string) => void
}

export function Plant3D({ markers, cameraHandle, grid, gridFocus, selection, onSelect, onFail,
  caption = 'Animation is illustrative, not measured.' }: Props) {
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
      <div className="p3-stage" role="img" aria-label={gridFocus
        ? 'Transmission towers, substation and three feeder groups. Readings follow in the tables.'
        : 'Three-dimensional illustration of the plant. To pick equipment from the keyboard, switch to the List view.'}>
        <SceneBoundary onFail={onFail}>
          <Suspense fallback={null}>
            <ThermalPowerPlant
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
