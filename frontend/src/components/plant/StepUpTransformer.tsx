import { Detailed } from '@react-three/drei'
import { FlowingParticles } from './motion'
import { useEffect, useRef } from 'react'
import { useFrame, useThree } from '@react-three/fiber'
import * as THREE from 'three'
import { coolerFans, transformerReadings, transformerUpdates } from './drive'
import { Box, Cylinder, Foundation, InstancedBoxes, InstancedCylinders, Member, Pipe, SelectionBounds } from './industrial'
import { metal } from './materials'
import type { BoxPlacement, CylinderPlacement, Vec3 } from './industrial'

/* The generator step-up transformer (21/400 kV) beside the generator: tank, high- and low-voltage bushings, conservator,
   four forced-oil cooler groups (three duty, one standby), the isolated-phase bus duct from the generator and a stub of
   the 400 kV gantry. Each group's fan turns only while that group gives its running signal (drive.ts), so a group that
   is commanded but not running stands still. In the historical replay every fan stands still: it has no transformer data. */

const AT: Vec3 = [13, 0, 9.6]
const TANK = { length: 4.4, height: 3, depth: 2.2, bottom: 0.55 }
const TOP = TANK.bottom + TANK.height
const PHASES = [-1.1, 0, 1.1]
const GROUP_X = [-1.65, -0.55, 0.55, 1.65]
const COOLER_Z = TANK.depth / 2 + 0.62
const FAN_Z = COOLER_Z + 0.46
const GANTRY_X = 3.55
const FAN_RATE = 9 // rad/s at full speed
const MAX_DELTA = 0.1

const tankRibs: BoxPlacement[] = Array.from({ length: 13 }, (_, i) => ({
  position: [-TANK.length / 2 + 0.3 + i * 0.32, TANK.bottom + TANK.height / 2, -TANK.depth / 2 - 0.04] as Vec3,
  size: [0.07, TANK.height - 0.3, 0.08] as Vec3,
}))
const coolerFins = (x: number): BoxPlacement[] =>
  Array.from({ length: 7 }, (_, i) => ({ position: [x - 0.36 + i * 0.12, 2, COOLER_Z] as Vec3, size: [0.035, 2.2, 0.7] as Vec3 }))
const allFins: BoxPlacement[] = GROUP_X.flatMap(coolerFins)

/* The bus duct, in plant coordinates: up from the generator, over the cooling-water return, down onto the low-voltage
   bushings. Extra points beside each bend keep the straight runs straight. */
const BUS: Vec3[][] = PHASES.map((x) => [
  [AT[0] + x, 4.3, 1.4],
  [AT[0] + x, 4.85, 1.5],
  [AT[0] + x, 5, 2.1],
  [AT[0] + x, 5, AT[2] - 1.6],
  [AT[0] + x, 4.85, AT[2] - 1.0],
  [AT[0] + x, TOP + 0.75, AT[2] - 0.6],
])

function OilIndicators() {
  const invalidate = useThree((state) => state.invalidate)
  useEffect(() => {
    const redraw = () => invalidate()
    transformerUpdates.addEventListener('change', redraw)
    return () => transformerUpdates.removeEventListener('change', redraw)
  }, [invalidate])
  const gauge = useRef<THREE.Mesh>(null)
  const tray = useRef<THREE.Mesh>(null)
  const accessSpill = useRef<THREE.Mesh>(null)
  const heat = useRef<THREE.Mesh>(null)
  useFrame(() => {
    const { level, wet, hot, available } = transformerReadings
    if (gauge.current) {
      gauge.current.visible = available
      gauge.current.scale.y = level
      gauge.current.position.y = TOP + 1.2 + 0.35 * level
    }
    if (tray.current) tray.current.visible = available && wet
    if (accessSpill.current) {
      const scale = transformerReadings.accessSpillScale
      accessSpill.current.visible = scale > 0
      accessSpill.current.scale.set(1.35 * scale, 0.5 * scale, 1)
    }
    if (heat.current) heat.current.visible = available && hot
  })
  return <>
    <mesh ref={gauge} position={[-0.6, TOP + 1.2, -1.39]} visible={false}>
      <boxGeometry args={[0.12, 0.7, 0.05]} /><meshBasicMaterial color="#edb651" />
    </mesh>
    <mesh ref={tray} position={[0, 0.56, 2.15]} visible={false}>
      <boxGeometry args={[5.5, 0.04, 0.55]} /><meshBasicMaterial color="#ea972a" />
    </mesh>
    <mesh ref={accessSpill} name="AccessAreaOil" position={[0, 0.18, 3.25]} rotation={[-Math.PI / 2, 0, 0]} visible={false}>
      <circleGeometry args={[1, 40]} />
      <meshStandardMaterial color="#a66321" roughness={0.22} metalness={0.15} />
    </mesh>
    <mesh ref={heat} position={[0, TOP + 0.14, 0]} visible={false}>
      <boxGeometry args={[4.4, 0.04, 2.2]} /><meshBasicMaterial color="#de5734" />
    </mesh>
  </>
}

function CoolerFan({ group }: { group: number }) {
  const rotor = useRef<THREE.Group>(null)
  useFrame((_, delta) => {
    if (rotor.current) rotor.current.rotation.z += Math.min(delta, MAX_DELTA) * FAN_RATE * coolerFans[group]
  })
  return (
    <group position={[GROUP_X[group], 2, FAN_Z]} name={`CoolerFan-${group + 1}`}>
      <mesh material={metal.frameDark}>
        <torusGeometry args={[0.4, 0.05, 8, 28]} />
      </mesh>
      <group ref={rotor}>
        <Cylinder position={[0, 0, 0]} radius={0.09} length={0.14} material={metal.casingDark} rotation={[Math.PI / 2, 0, 0]} radialSegments={14} />
        {[0, 1, 2, 3].map((blade) => (
          <mesh key={blade} rotation={[0, 0.35, (blade * Math.PI) / 2]} position={[0, 0, 0.02]} material={metal.casingLight}>
            <boxGeometry args={[0.1, 0.62, 0.02]} />
          </mesh>
        ))}
      </group>
      {[-1, 1].map((side) => (
        <Member key={side} from={[side * 0.4, 0, -0.05]} to={[side * 0.4, 0, -0.3]} width={0.05} material={metal.frameDark} />
      ))}
    </group>
  )
}

function CoolerGroup({ group }: { group: number }) {
  const x = GROUP_X[group]
  return (
    <group name={`CoolerGroup-${group + 1}`}>
      <Box position={[x, 3.2, COOLER_Z]} size={[0.98, 0.16, 0.78]} material={metal.casingDark} />
      <Box position={[x, 0.82, COOLER_Z]} size={[0.98, 0.16, 0.78]} material={metal.casingDark} />
      {[3.05, 0.95].map((y) => (
        <Cylinder key={y} position={[x, y, TANK.depth / 2 + 0.16]} radius={0.08} length={0.34} material={metal.casing} rotation={[Math.PI / 2, 0, 0]} radialSegments={10} />
      ))}
      <Cylinder position={[x + 0.3, 0.72, COOLER_Z + 0.5]} radius={0.13} length={0.36} material={metal.casingDark} rotation={[0, 0, Math.PI / 2]} radialSegments={12} />
      <CoolerFan group={group} />
    </group>
  )
}

// The instrument tray follows the outside of the phase duct support frames.
const tray: BoxPlacement[] = [0, 0.38].map(offset => ({
  position: [14.65 + offset, 4.72, 5.2], size: [0.055, 0.12, 7.6],
}))
const rungs: BoxPlacement[] = Array.from({ length: 26 }, (_, i) => ({
  position: [14.84, 4.69, 1.45 + i * 0.3], size: [0.38, 0.04, 0.045],
}))
const cables: CylinderPlacement[] = [0, 1, 2].map(i => ({
  position: [14.73 + i * 0.105, 4.75, 5.2], radius: 0.035, length: 7.6, rotation: [Math.PI / 2, 0, 0],
}))

const skirts: CylinderPlacement[] = PHASES.flatMap(x =>
  Array.from({ length: 7 }, (_, i): CylinderPlacement => ({
    position: [x, TOP + 0.65 + i * 0.28, 0.4], radius: 0.22, length: 0.045,
  })),
)
const stems: CylinderPlacement[] = PHASES.map(x => ({
  position: [x, TOP + 1.45, 0.4], radius: 0.11, length: 2.2,
}))
const terminals: CylinderPlacement[] = PHASES.flatMap((x): CylinderPlacement[] => [
  { position: [x, TOP + 0.2, 0.4], radius: 0.2, length: 0.4 },
  { position: [x, TOP + 2.62, 0.4], radius: 0.08, length: 0.16 },
])

export default function StepUpTransformer({ selected, onSelect }: { selected: boolean; onSelect: () => void }) {
  return (
    <group
      name="StepUpTransformer"
      onClick={(event) => {
        event.stopPropagation()
        onSelect()
      }}
    >
      <group name="IsolatedPhaseBusDuct">
        <InstancedBoxes placements={tray} material={metal.rail} />
        <InstancedCylinders placements={cables} material={metal.belt} radialSegments={8} />
        <Detailed distances={[0, 37]} position={[14.84, 4.69, 5.2]}>
          <group position={[-14.84, -4.69, -5.2]}><InstancedBoxes placements={rungs} material={metal.rail} /></group>
          <group />
        </Detailed>
        {BUS.map((points, i) => (
          <Pipe key={i} points={points} radius={0.17} material={metal.casingLight} segments={40} />
        ))}
        {BUS.map((points, index) => (
          <FlowingParticles key={'energy-' + index} points={points} offset={[0, 0.2, 0]} drive="electrical"
            color="#5be1c7" count={4} radius={0.095} speed={0.28} />
        ))}
        {[3, 6.2].map((z) => (
          <Member key={z} from={[AT[0] - 1.6, 0.3, z]} to={[AT[0] - 1.6, 5, z]} width={0.16} material={metal.frameDark} />
        ))}
        {[3, 6.2].map((z) => (
          <Member key={`beam-${z}`} from={[AT[0] - 1.6, 4.72, z]} to={[AT[0] + 1.6, 4.72, z]} width={0.14} material={metal.frameDark} />
        ))}
        {[3, 6.2].map((z) => (
          <Member key={`col-${z}`} from={[AT[0] + 1.6, 0.3, z]} to={[AT[0] + 1.6, 4.72, z]} width={0.16} material={metal.frameDark} />
        ))}
      </group>
      <group position={AT}>
        <OilIndicators />
        <SelectionBounds equipment="StepUpTransformer" size={[8.2, 7.2, 5.4]} position={[0.5, 3.4, 0.4]} visible={selected} />
        <Foundation position={[0, 0.1, 0.3]} size={[6.2, 0.4, 4.6]} />
        <Box position={[0, 0.48, 0.3]} size={[6, 0.12, 4.4]} material={metal.platform} />
        <Box position={[0, TANK.bottom + TANK.height / 2, 0]} size={[TANK.length, TANK.height, TANK.depth]} material={metal.generator} castShadow receiveShadow />
        <Box position={[0, TOP + 0.06, 0]} size={[TANK.length + 0.2, 0.12, TANK.depth + 0.2]} material={metal.casingDark} />
        <InstancedBoxes placements={tankRibs} material={metal.casing} />
        <InstancedCylinders placements={skirts} material={metal.ceramic} radialSegments={16} />
        <InstancedCylinders placements={stems} material={metal.ceramic} radialSegments={14} />
        <InstancedCylinders placements={terminals} material={metal.casingDark} radialSegments={14} />
        {PHASES.map((x) => (
          <group key={`lv-${x}`} position={[x, TOP, -0.6]}>
            <Cylinder position={[0, 0.25, 0]} radius={0.17} length={0.5} material={metal.casingLight} radialSegments={14} />
          </group>
        ))}
        <group name="Conservator">
          <Cylinder position={[-0.6, TOP + 1.55, -0.95]} radius={0.42} length={2.6} material={metal.casing} rotation={[0, 0, Math.PI / 2]} radialSegments={22} />
          {[-1.6, 0.4].map((x) => (
            <Member key={x} from={[x, TOP, -0.95]} to={[x, TOP + 1.2, -0.95]} width={0.1} material={metal.frameDark} />
          ))}
          <Member from={[-1.4, TOP + 1.15, -0.95]} to={[-1.4, TOP + 0.1, -0.6]} width={0.07} material={metal.casingDark} />
        </group>
        <InstancedBoxes placements={allFins} material={metal.casing} />
        {GROUP_X.map((_, group) => <CoolerGroup key={group} group={group} />)}
        <group name="GantryStub">
          {[-1.2, 1.4].map((z) => (
            <Member key={z} from={[GANTRY_X, 0.4, z]} to={[GANTRY_X, 6.6, z]} width={0.22} material={metal.frame} />
          ))}
          <Member from={[GANTRY_X, 6.45, -1.4]} to={[GANTRY_X, 6.45, 1.6]} width={0.22} material={metal.frame} />
          <Member from={[GANTRY_X, 0.4, -1.2]} to={[GANTRY_X, 6.45, 1.4]} width={0.07} material={metal.frameDark} />
          {PHASES.map((x, i) => (
            <Member key={x} from={[x, TOP + 2.7, 0.4]} to={[GANTRY_X, 6.3, -0.8 + i * 1.1]} width={0.035} material={metal.frameDark} />
          ))}
        </group>
      </group>
    </group>
  )
}
