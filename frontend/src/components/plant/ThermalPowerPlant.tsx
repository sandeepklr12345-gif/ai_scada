import { Resolution, type Quality } from './Resolution'
import { RoomEnvironment } from 'three/addons/environments/RoomEnvironment.js'
import { PMREMGenerator } from 'three'
import { memo, useEffect, useMemo, useRef } from 'react'
import type { Ref, RefObject } from 'react'
import { Canvas, useFrame, useThree } from '@react-three/fiber'
import { Grid } from '@react-three/drei'
import { Matrix4, Vector3 } from 'three'
import { PlantControls } from './PlantControls'
import CoalHandlingSystem from './CoalSystem'
import BoilerSystem from './BoilerSystem'
import Chimney from './Chimney'
import CondenserSystem from './CondenserSystem'
import CoolingSystem from './CoolingSystem'
import FeedwaterSystem from './FeedwaterSystem'
import Generator from './Generator'
import type { GridState } from '../../sim/client'
import { GridNetwork } from './GridNetwork'
import StepUpTransformer from './StepUpTransformer'
import ProcessPipes from './ProcessPipes'
import TurbineSystem from './TurbineSystem'
import type { EquipmentId, EquipmentSelection } from './equipment'
import type { CameraHandle } from './focus'
import { homePosition } from './focus'
import type { LabelBox } from './labels'
import { PLANT_LABELS, equipmentAt, fits } from './labels'
import { SelectionBounds, SharedGeometry } from './industrial'
import type { Markers } from '../../sim/equipmentSignals'
import { PlantYard } from './PlantYard'
import { tintFlows } from './materials'
import { MarkerContext, PlantPaletteContext, usePlantPalette } from './palette'
import type { PlantPalette } from './palette'

/** Moves the page's label elements to where their points are on screen. The labels are ordinary page elements
    (drawn by the view), so no second React root is needed inside the scene. */
function LabelProjector({ targets, selected, hover, markers }: {
  targets: RefObject<Array<HTMLElement | null>>
  selected?: EquipmentId
  hover?: EquipmentId | null
  markers: Markers
}) {
  const point = useMemo(() => new Vector3(), [])
  const invalidate = useThree(state => state.invalidate)
  const size = useThree(state => state.size)
  const previous = useMemo(() => new Matrix4(), [])
  const projection = useMemo(() => new Matrix4(), [])
  const dirty = useRef(true)
  const order = useMemo(() => {
    const rank = (id: EquipmentId) => {
      const marker = markers[id]
      if (marker === 'Trip' || marker === 'Critical') return 5
      if (marker === 'Warning') return 4
      if (marker) return 3
      return id === hover ? 2 : id === selected ? 1 : 0
    }
    return PLANT_LABELS.map((_, i) => i).sort((a, b) => rank(PLANT_LABELS[b].id) - rank(PLANT_LABELS[a].id))
  }, [selected, hover, markers])
  useEffect(() => {
    const refresh = () => { dirty.current = true; invalidate() }
    refresh()
    if (typeof ResizeObserver === 'undefined') return
    const observer = new ResizeObserver(refresh)
    for (const node of targets.current) if (node) observer.observe(node)
    return () => observer.disconnect()
  }, [targets, invalidate, size])
  useEffect(() => { dirty.current = true; invalidate() }, [order, invalidate])
  useFrame(({ camera }) => {
    projection.multiplyMatrices(camera.projectionMatrix, camera.matrixWorldInverse)
    if (!dirty.current && previous.equals(projection)) return
    dirty.current = false
    previous.copy(projection)
    const placed: LabelBox[] = []
    const updates = order.map(index => {
      const node = targets.current[index]
      if (!node) return
      point.set(...PLANT_LABELS[index].position).applyMatrix4(projection)
      const x = (point.x + 1) * size.width / 2
      const y = (1 - point.y) * size.height / 2
      const box = { x, y, w: node.offsetWidth, h: node.offsetHeight }
      const show = Math.abs(point.z) <= 1 && fits(box, placed, size.width, size.height)
      if (show) placed.push(box)
      return { node, show, x, y }
    })
    for (const item of updates) {
      if (!item) continue
      const { node, show, x, y } = item
      node.style.visibility = show ? 'visible' : 'hidden'
      if (show) node.style.transform = `translate(-50%, -50%) translate(${x}px, ${y}px)`
    }
  })
  return null
}

/** Tells the page once that the first frame has been drawn, so it can drop its "loading" note. */
function FirstFrame({ onFrame }: { onFrame: () => void }) {
  const done = useRef(false)
  useFrame(() => {
    if (done.current) return
    done.current = true
    onFrame()
  })
  return null
}

/** Retints the shared fluid materials when the theme changes, and draws one frame (the scene may be on demand). */
function PaletteSync({ palette }: { palette: PlantPalette }) {
  const invalidate = useThree((state) => state.invalidate)
  useEffect(() => {
    tintFlows(palette)
    invalidate()
  }, [palette, invalidate])
  return null
}

type Hover = (id: EquipmentId | null) => void
const emptyMarkers: Markers = {}

function PlantModel({
  onHover,
  selected,
  setSelected,
}: {
  selected: EquipmentSelection | null
  onHover?: Hover
  setSelected: (equipment: EquipmentSelection | null) => void
}) {
  const select = (id: EquipmentId, instance?: number) => () => setSelected({ id, instance })

  return (
    <group
      name="ThermalPowerPlant"
      onPointerMove={onHover && (event => {
        if (event.pointerType === 'touch' || event.buttons) return
        event.stopPropagation()
        onHover(equipmentAt(event.object))
      })}
      onPointerOut={onHover && (() => onHover(null))}
      onClick={(event) => {
        event.stopPropagation()
        setSelected(null)
      }}
    >
      {/* The simulator reports one measurement for each bank, never an individual unit. */}
      <SelectionBounds equipment="CoalMill" position={[-10, 2, 0]} size={[3.4, 3.8, 8.6]} visible={false} />
      <SelectionBounds equipment="FeedwaterPump" position={[0.25, 1.1, 8.2]} size={[6.9, 2.2, 2.5]} visible={false} />
      <CoalHandlingSystem
        selected={selected?.id === 'CoalHandlingSystem'}
        onSelect={select('CoalHandlingSystem')}
        selectedMillIndex={selected?.id === 'CoalMill' ? selected.instance ?? null : null}
        onSelectMill={(instance) => setSelected({ id: 'CoalMill', instance })}
      />
      <BoilerSystem selected={selected?.id === 'BoilerSystem'} onSelect={select('BoilerSystem')} />
      <Chimney selected={selected?.id === 'Chimney'} onSelect={select('Chimney')} />
      <TurbineSystem selected={selected?.id === 'TurbineSystem'} onSelect={select('TurbineSystem')} />
      <Generator selected={selected?.id === 'Generator'} onSelect={select('Generator')} />
      <StepUpTransformer selected={selected?.id === 'StepUpTransformer'} onSelect={select('StepUpTransformer')} />
      <CondenserSystem selected={selected?.id === 'CondenserSystem'} onSelect={select('CondenserSystem')} />
      <FeedwaterSystem
        selected={selected?.id === 'FeedwaterSystem'}
        onSelect={select('FeedwaterSystem')}
        selectedPumpIndex={selected?.id === 'FeedwaterPump' ? selected.instance ?? null : null}
        onSelectPump={(instance) => setSelected({ id: 'FeedwaterPump', instance })}
      />
      <CoolingSystem selected={selected?.id === 'CoolingSystem'} onSelect={select('CoolingSystem')} />
      <ProcessPipes selected={selected?.id === 'ProcessPipes'} onSelect={select('ProcessPipes')} />
    </group>
  )
}

function Reflections() {
  const get = useThree(state => state.get)
  useEffect(() => {
    const { gl, scene, invalidate } = get()
    const room = new RoomEnvironment()
    const pmrem = new PMREMGenerator(gl)
    const target = pmrem.fromScene(room, 0.04)
    const previous = scene.environment
    const intensity = scene.environmentIntensity
    scene.environment = target.texture
    scene.environmentIntensity = 0.52
    room.dispose()
    pmrem.dispose()
    invalidate()
    return () => {
      scene.environment = previous
      scene.environmentIntensity = intensity
      target.dispose()
    }
  }, [get])
  return null
}

function ThermalPowerPlant({
  quality = 'High',
  showcase = false,
  markers = emptyMarkers,
  hover,
  onHover,
  grid,
  gridFocus = false,
  cameraHandle,
  selection,
  onSelectionChange,
  still = false,
  onContextLost,
  onFirstFrame,
  labels,
}: {
  quality?: Quality
  showcase?: boolean
  markers?: Markers
  hover?: EquipmentId | null
  onHover?: Hover
  grid?: GridState
  gridFocus?: boolean
  cameraHandle?: Ref<CameraHandle>
  selection: EquipmentSelection | null
  onSelectionChange: (selection: EquipmentSelection | null) => void
  /** True when the person asked for reduced motion: the scene then draws only when something changes. */
  still?: boolean
  onContextLost?: () => void
  onFirstFrame?: () => void
  /** The page's label elements, in the order of PLANT_LABELS. */
  labels: RefObject<Array<HTMLElement | null>>
}) {
  const palette = usePlantPalette()
  const { dark } = palette

  return (
    <Canvas
      camera={{
        position: gridFocus ? [43, 25, 51] : homePosition,
        fov: gridFocus ? 34 : 42,
        near: 0.1,
        far: 180,
      }}
      dpr={[1, 1.25]}
      shadows="percentage"
      frameloop={still ? 'demand' : 'always'}
      gl={{ antialias: true, alpha: false }}
      onCreated={({ gl }) => gl.domElement.addEventListener('webglcontextlost', () => onContextLost?.())}
      onPointerMissed={() => onSelectionChange(null)}
    >
      <PlantPaletteContext.Provider value={palette}>
        <color attach="background" args={[palette.background]} />
        <Resolution quality={quality} still={still} />
        {quality !== 'Low' && <Reflections />}
        {showcase && <fog attach="fog" args={[palette.background, 50, 135]} />}
        <ambientLight intensity={dark ? 0.42 : 0.65} />
        <hemisphereLight args={['#E3E8E3', '#474C48', dark ? 0.7 : 0.95]} />
        <directionalLight
          color={showcase ? '#ffca92' : '#fff1da'} position={showcase ? [24, 14, 12] : [16, 24, 18]}
          intensity={dark ? 2.6 : 2.2}
          castShadow={quality !== 'Low'}
          shadow-mapSize={[2048, 2048]}
          shadow-camera-near={0.5}
          shadow-camera-far={90}
          shadow-camera-left={-24}
          shadow-camera-right={24}
          shadow-camera-top={26}
          shadow-camera-bottom={-24}
          shadow-bias={-0.00015}
          shadow-normalBias={0.02}
        />
        <directionalLight position={[-16, 12, -10]} intensity={dark ? 0.8 : 0.9} />
        <mesh position={[0, -0.265, 0]} rotation={[-Math.PI / 2, 0, 0]} receiveShadow>
          <planeGeometry args={[58, 52]} />
          <shadowMaterial transparent opacity={dark ? 0.4 : 0.22} />
        </mesh>
        <Grid
          args={[46, 42]}
          position={[0, 0.14, 0]}
          cellSize={1}
          cellThickness={0.35}
          cellColor={palette.gridCell}
          sectionSize={5}
          sectionThickness={0.65}
          sectionColor={palette.gridSection}
          fadeDistance={48}
          fadeStrength={1}
          infiniteGrid
        />
        <SharedGeometry />
        <PlantYard />
        <MarkerContext.Provider value={markers}>
          <PlantModel selected={selection} setSelected={onSelectionChange} onHover={onHover} />
        </MarkerContext.Provider>
        {grid && <GridNetwork grid={grid} />}
        {!gridFocus && <LabelProjector markers={markers} hover={hover} targets={labels} selected={selection?.id} />}
        {onFirstFrame ? <FirstFrame onFrame={onFirstFrame} /> : null}
        <PlantControls gridFocus={gridFocus} still={still} cameraHandle={cameraHandle} />
        <PaletteSync palette={palette} />
      </PlantPaletteContext.Provider>
    </Canvas>
  )
}

export default memo(ThermalPowerPlant)
