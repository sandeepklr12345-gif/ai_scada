import { memo } from 'react'
import type { BoxPlacement } from './industrial'
import { Box, InstancedBoxes } from './industrial'
import { metal } from './materials'

// The pad is 36 by 30 scene units. Keep the centre open for the process equipment
// and leave two entrances on the south edge. The transmission bus passes overhead.
const paving: BoxPlacement[] = []
const curbs: BoxPlacement[] = []
const fence: BoxPlacement[] = []

function walkway(x: number, z: number, length: number, across = true) {
  const count = Math.ceil(length / 1.6)
  const step = length / count
  for (let i = 0; i < count; i++) {
    const d = (i + 0.5) * step - length / 2
    paving.push({
      position: across ? [x + d, 0.173, z] : [x, 0.173, z + d],
      size: across ? [step - 0.025, 0.025, 0.83] : [0.83, 0.025, step - 0.025],
    })
  }
}
walkway(0, 13.4, 34)
walkway(0, -13.6, 34)
walkway(-16.58, -0.1, 26.16, false)
walkway(-5, 10, 5.95, false)
walkway(7.5, 10, 5.95, false)
walkway(-0.5, 6.6, 13.5)
walkway(16.55, -4, 18.3, false)

function railing(x: number, z: number, length: number, across = true) {
  const sections = Math.ceil(length / 2)
  const at = (offset: number, y: number): [number, number, number] =>
    across ? [x + offset, y, z] : [x, y, z + offset]
  curbs.push({ position: at(length / 2, 0.21), size: across ? [length, 0.1, 0.17] : [0.17, 0.1, length] })
  for (let n = 0; n <= sections; n++) {
    fence.push({ position: at(length * n / sections, 0.72), size: [0.075, 1, 0.075] })
  }
  for (const y of [0.55, 0.88, 1.18]) {
    fence.push({ position: at(length / 2, y), size: across ? [length, 0.045, 0.05] : [0.05, 0.045, length] })
  }
}
railing(-17.5, -14.5, 35)
for (const side of [-17.5, 17.5]) railing(side, -14.4, 28.8, false)
railing(-17.5, 14.5, 11)
railing(-3.5, 14.5, 9.5)
railing(9, 14.5, 8.5)

// Static batches keep geometry out of the machine hit targets and add three draw calls per pass.
export const PlantYard = memo(function PlantYard() {
  return (
    <group name="Plant yard">
      <Box position={[0, -0.08, 0]} size={[36, 0.36, 30]} material={metal.concrete} receiveShadow />
      <Box position={[0, 0.12, 0]} size={[35.5, 0.08, 29.5]} material={metal.asphalt} receiveShadow />
      <InstancedBoxes placements={paving} material={metal.rail} />
      <InstancedBoxes placements={curbs} material={metal.concrete} />
      <InstancedBoxes placements={fence} material={metal.boilerFrame} />
    </group>
  )
})
