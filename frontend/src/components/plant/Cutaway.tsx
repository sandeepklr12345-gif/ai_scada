import { useEffect, useRef, useState } from 'react'
import { Canvas, useFrame, useThree } from '@react-three/fiber'
import { OrbitControls } from '@react-three/drei'
import type { Group } from 'three'
import { Box, Cylinder, InstancedCylinders, SharedGeometry } from './industrial'
import type { CylinderPlacement, Vec3 } from './industrial'
import { metal } from './materials'
import { useReducedMotion } from '../../views/environment'

const labels = {
  BoilerSystem: 'Water walls · upper drum · lower header',
  TurbineSystem: 'Shaft · blade stages · split casing',
  Generator: 'Rotor · stator windings · housing',
  CondenserSystem: 'Water boxes · tube bundle · shell',
  StepUpTransformer: 'Core · windings · tank cover',
}

const paths = {
  BoilerSystem: 'Burners heat the vertical water walls. Steam collects in the upper drum and passes to the superheater.',
  TurbineSystem: 'Steam expands from left to right across successively larger blade stages, turning the shaft.',
  Generator: 'The turbine drives the central rotor. Its rotating magnetic field induces voltage in the surrounding stator windings.',
  CondenserSystem: 'Cooling water passes through the tubes. Exhaust steam condenses outside them and drains into the hotwell.',
  StepUpTransformer: 'Three wound limbs share a steel core. Magnetic flux couples each low-voltage winding to its high-voltage winding.',
}
type Unit = keyof typeof paths
const horizontal: Vec3 = [0, 0, Math.PI / 2]
const rows = (count: number, make: (i: number) => CylinderPlacement) =>
  Array.from({ length: count }, (_, i) => make(i))
const banks = {
  BoilerSystem: rows(20, i => ({ position: [(i % 10 - 4.5) * 0.36, 0, i < 10 ? -0.19 : 0.19], radius: 0.07, length: 1.9 })),
  TurbineSystem: rows(10, i => ({ position: [i * 0.38 - 1.71, 0, 0], radius: 0.4 + i * 0.066, length: 0.13, rotation: horizontal })),
  Generator: rows(16, i => ({ position: [0, Math.sin(i * Math.PI / 8) * 0.88, Math.cos(i * Math.PI / 8) * 0.88], radius: 0.11, length: 3.45, rotation: horizontal })),
  CondenserSystem: rows(35, i => ({ position: [0, (i % 5 - 2) * 0.29, (Math.floor(i / 5) - 3) * 0.26], radius: 0.085, length: 3.8, rotation: horizontal })),
  StepUpTransformer: rows(27, i => ({ position: [(Math.floor(i / 9) - 1) * 1.33, (i % 9 - 4) * 0.19, 0], radius: 0.53, length: 0.145 })),
}
function Section({ unit, open, still }: { unit: Unit; open: boolean; still: boolean }) {
  const shell = useRef<Group>(null)
  // Changing a ref-driven target alone does not wake a demand-rendered canvas.
  const invalidate = useThree(state => state.invalidate)
  useEffect(() => { invalidate() }, [open, still, invalidate])
  useFrame((_, dt) => {
    if (!shell.current) return
    const p = shell.current.position
    const goal = open ? 2.7 : 0
    if (still || Math.abs(goal - p.y) < 0.005) p.y = goal
    else {
      p.y += (goal - p.y) * (1 - Math.exp(-7 * Math.min(dt, 0.1)))
      invalidate()
    }
  })
  return <group position={[0, -0.9, 0]}>
    <SharedGeometry />
    <Box position={[0, -1.23, 0]} size={[4.8, 0.18, 2.6]} material={metal.frameDark} />
    <InstancedCylinders placements={banks[unit]} material={unit === 'TurbineSystem' ? metal.casing : metal.copper} />
    {(unit === 'TurbineSystem' || unit === 'Generator') &&
      <Cylinder position={[0, 0, 0]} rotation={horizontal} radius={unit === 'Generator' ? 0.58 : 0.22} length={5.4} material={metal.generator} />}
    {unit === 'StepUpTransformer' && <>
      {[-1.33, 0, 1.33].map(x => <Box key={x} position={[x, 0, 0]} size={[0.56, 2, 0.56]} />)}
      {[-1, 1].map(y => <Box key={y} position={[0, y, 0]} size={[3.35, 0.2, 0.65]} />)}
    </>}
    {unit === 'BoilerSystem' && [-0.93, 0.93].map(y =>
      <Cylinder key={y} position={[0, y, 0]} rotation={horizontal} radius={0.26} length={3.9} material={metal.steam} />)}
    {unit === 'CondenserSystem' && [-1.95, 1.95].map(x =>
      <Box key={x} position={[x, 0, 0]} size={[0.2, 1.6, 1.94]} material={metal.water} />)}
    <group ref={shell}>
      <Box position={[0, 1.23, 0]} size={[4.6, 0.12, 2.46]} material={metal.jacket} />
      {[-1.17, 1.17].map(z => <Box key={z} position={[0, 0, z]} size={[4.6, 2.36, 0.12]} material={metal.casing} />)}
    </group>
  </group>
}
export default function Cutaway({ unit }: { unit: Unit }) {
  const [open, setOpen] = useState(true)
  const still = useReducedMotion()
  return <section aria-label="Educational exploded view">
    <div style={{ height: 280 }}>
      <Canvas frameloop="demand" dpr={1} camera={{ position: [4, 3, 10], fov: 42 }}>
        <hemisphereLight intensity={2.1} />
        <directionalLight position={[-3, 2, -1]} intensity={2} />
        <directionalLight position={[4, 6, 5]} intensity={3.2} />
        <Section unit={unit} open={open} still={still} />
        <OrbitControls enablePan={false} enableDamping={!still} minDistance={5} maxDistance={20} />
      </Canvas>
    </div>
    <button type="button" className="dx-btn" onClick={() => setOpen(!open)}>{open ? 'Close casing' : 'Lift casing'}</button>
    <h3 className="dx-h3">{labels[unit]}</h3>
    <p className="dx-small">{paths[unit]}</p>
    <p className="dx-small">Illustrative section · drag to rotate · dimensions and casing are schematic.</p>
  </section>
}
