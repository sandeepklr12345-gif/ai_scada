import { memo } from 'react'
import { MeshStandardMaterial } from 'three'
import type { GridState } from '../../sim/client'
import { Box, Cylinder, Foundation, Member, Pipe } from './industrial'
import { metal } from './materials'
import type { Vec3 } from './industrial'

const live = new MeshStandardMaterial({ color: '#28bbab', emissive: '#084b42' })
const stressed = new MeshStandardMaterial({ color: '#ef942d', emissive: '#843400' })
const phases = [-1, 0, 1]
const lineSides = [-1, 1]
const levels = [0.4, 2.6, 4.8, 7, 9.2]

const Tower = memo(function Tower({ x }: { x: number }) {
  const corner = (side: number, y: number): Vec3 => [0, y, side * (1.25 - y * 0.1)]
  return (
    <group position={[x, 0, 0]}>
      <Foundation position={[0, 0, 0]} size={[1.4, 0.32, 3.1]} />
      {lineSides.map(side => (
        <group key={side}>
          <Member from={corner(side, 0.4)} to={corner(side, 9.2)} width={0.14} />
          {levels.slice(1).map((y, i) => (
            <Member key={y} from={corner(side, levels[i])} to={corner(-side, y)} width={0.065} />
          ))}
        </group>
      ))}
      {phases.map(phase => (
        <group key={phase} position={[0, 7.6 + phase * 1.55, 0]}>
          <Box position={[0, 0, 0]} size={[0.2, 0.13, 5.6]} />
          {lineSides.map(side => (
            <group key={side}>
              <Member from={[0, -0.7, 0]} to={[0, 0, side * 2.6]} width={0.085} />
              <Cylinder position={[0, -0.3, side * 2.5]} radius={0.11} length={0.6} material={metal.casingLight} />
            </group>
          ))}
        </group>
      ))}
    </group>
  )
})

const Substation = memo(function Substation() {
  return (
    <group name="Receiving substation">
      <Foundation position={[38, 0, 0]} size={[9, 0.34, 11]} />
      {lineSides.map(side => (
        <Member key={side} from={[34.5, 0.4, side * 4]} to={[34.5, 6.5, side * 4]} width={0.19} />
      ))}
      <Box position={[34.5, 6.4, 0]} size={[0.22, 0.2, 8.4]} />
      {[36.5, 40].map(x => (
        <group key={x} position={[x, 0.4, 0]}>
          <Box position={[0, 1.45, 0]} size={[2.4, 2.9, 4.5]} material={metal.casing} />
          {Array.from({ length: 9 }, (_, i) => (
            <Box key={i} position={[-1 + i * 0.25, 1.4, 0]} size={[0.09, 2.2, 5.3]} material={metal.frameDark} />
          ))}
          {phases.map(z => (
            <Cylinder key={z} position={[0, 3.55, z * 1.5]} radius={0.16} length={1.3} material={metal.casingLight} />
          ))}
        </group>
      ))}
    </group>
  )
})

const District = memo(function District({ index }: { index: number }) {
  const height = [2.2, 1.4, 4.3][index]
  return (
    <group position={[49, 0, (index - 1) * 7]}>
      <Foundation position={[0, 0, 0]} size={[7, 0.34, 5.8]} />
      {lineSides.map(side => (
        <group key={side} position={[side * 1.55, 0.4, 0]}>
          <Box position={[0, height / 2, 0]} size={[2.5, height, 3.7]} material={metal.casingLight} />
          <Box position={[0, height, 0]} size={[2.75, 0.2, 4]} material={metal.frameDark} />
          {Array.from({ length: Math.floor(height) }, (_, i) => (
            <Box key={i} position={[0, 0.65 + i, 1.86]} size={[2, 0.35, 0.05]} material={metal.gas} />
          ))}
          {index === 0 && <Cylinder position={[0.7, 3, -1]} radius={0.24} length={3.4} material={metal.casingDark} />}
        </group>
      ))}
    </group>
  )
})

/** Schematic distances. Each outgoing branch represents one equivalent feeder group. */
export function GridNetwork({ grid }: { grid: GridState }) {
  const powered = grid.sent_mw > 0
  const supply = powered ? live : metal.frameDark
  return (
    <group name="Transmission and distribution" position={[0, 0, 9.6]}>
      <Tower x={22} />
      <Tower x={29} />
      <Substation />
      {lineSides.map((side, index) => (
        <group key={side}>
          {phases.map((phase, i) => {
            const y = 7.3 + phase * 1.55
            const z = side * 2.5
            const end: Vec3 = [34.5, 6.4, z + phase * 0.75]
            const material = !powered || !grid.circuits[index] ? metal.frameDark : grid.loading_pct > 100 ? stressed : live
            return (
              <group key={phase}>
                <Pipe radius={0.047} material={material} points={[
                  [16.55, 6.3, -0.8 + i * 1.1], [19.2, 5.3 + phase * 0.75, z], [22, y, z],
                  [25.5, y - 1.1, z], [29, y, z], [32, 5.3 + phase * 0.65, z], end,
                ]} />
                <Member from={end} to={[36.5, 4.6, phase * 1.5]} width={0.065} material={material} />
              </group>
            )
          })}
        </group>
      ))}
      {grid.zones.map((zone, index) => {
        const z = (index - 1) * 7
        const material = zone.delivered_mw > 0 ? live : metal.frameDark
        return (
          <group key={zone.name} name={zone.name}>
            <Member from={[36.5, 4.6, z * 1.5 / 7]} to={[40, 4.6, z * 1.5 / 7]} material={supply} width={0.075} />
            <Member from={[44, 0, z]} to={[44, 3.6, z]} width={0.19} />
            <Pipe material={material} radius={0.08} points={[[40, 4.6, z * 1.5 / 7], [44, 3.6, z], [46.5, 0.5, z]]} />
            <District index={index} />
          </group>
        )
      })}
    </group>
  )
}
