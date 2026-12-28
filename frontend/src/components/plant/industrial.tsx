import { useContext, useLayoutEffect, useMemo, useRef } from 'react'
import * as THREE from 'three'
import { Edges } from '@react-three/drei'
import { metal } from './materials'
import type { EquipmentId } from './equipment'
import { MarkerContext, PlantPaletteContext } from './palette'

export type Vec3 = [number, number, number]

export type BoxPlacement = { position: Vec3; size: Vec3; rotation?: Vec3 }
export type CylinderPlacement = { position: Vec3; radius: number; length: number; rotation?: Vec3 }
export type MemberPlacement = { from: Vec3; to: Vec3; width?: number; depth?: number }

// R3F does not own geometry supplied by prop. Share immutable primitives
// across equipment and release their GPU allocations on final scene teardown.
const cube = new THREE.BoxGeometry()
const tubes = new Map<number, THREE.CylinderGeometry>()
function tube(segments: number) {
  if (!tubes.has(segments)) tubes.set(segments, new THREE.CylinderGeometry(1, 1, 1, segments))
  return tubes.get(segments)!
}
let users = 0
export function SharedGeometry() {
  useLayoutEffect(() => {
    users++
    return () => {
      if (--users) return
      cube.dispose()
      tubes.forEach(g => g.dispose())
    }
  }, [])
  return null
}

function instanceShade(index: number) {
  return 0.94 + (Math.sin(index * 12.9898 + 78.233) * 0.5 + 0.5) * 0.12
}

export function InstancedBoxes({
  placements,
  material = metal.frame,
}: {
  placements: BoxPlacement[]
  material?: THREE.Material
}) {
  const instances = useRef<THREE.InstancedMesh>(null)
  const transform = useMemo(() => new THREE.Object3D(), [])
  const instanceColor = useMemo(() => new THREE.Color(), [])

  useLayoutEffect(() => {
    const mesh = instances.current
    if (!mesh) return
    placements.forEach(({ position, size, rotation = [0, 0, 0] }, index) => {
      transform.position.set(...position)
      transform.rotation.set(...rotation)
      transform.scale.set(...size)
      transform.updateMatrix()
      mesh.setMatrixAt(index, transform.matrix)
      const shade = instanceShade(index)
      mesh.setColorAt(index, instanceColor.setRGB(shade, shade, shade))
    })
    mesh.instanceMatrix.needsUpdate = true
    if (mesh.instanceColor) mesh.instanceColor.needsUpdate = true
    mesh.computeBoundingSphere()
  }, [placements, transform, instanceColor])

  if (placements.length === 0) return null
  return (
    <instancedMesh ref={instances} args={[undefined, undefined, placements.length]} material={material} castShadow receiveShadow>
      <boxGeometry args={[1, 1, 1]} />
    </instancedMesh>
  )
}

export function InstancedCylinders({
  placements,
  material = metal.casingLight,
  radialSegments = 16,
}: {
  placements: CylinderPlacement[]
  material?: THREE.Material
  radialSegments?: number
}) {
  const instances = useRef<THREE.InstancedMesh>(null)
  const transform = useMemo(() => new THREE.Object3D(), [])
  const instanceColor = useMemo(() => new THREE.Color(), [])

  useLayoutEffect(() => {
    const mesh = instances.current
    if (!mesh) return
    placements.forEach(({ position, radius, length, rotation = [0, 0, 0] }, index) => {
      transform.position.set(...position)
      transform.rotation.set(...rotation)
      transform.scale.set(radius, length, radius)
      transform.updateMatrix()
      mesh.setMatrixAt(index, transform.matrix)
      const shade = instanceShade(index)
      mesh.setColorAt(index, instanceColor.setRGB(shade, shade, shade))
    })
    mesh.instanceMatrix.needsUpdate = true
    if (mesh.instanceColor) mesh.instanceColor.needsUpdate = true
    mesh.computeBoundingSphere()
  }, [placements, transform, instanceColor])

  if (placements.length === 0) return null
  return (
    <instancedMesh ref={instances} args={[undefined, undefined, placements.length]} material={material} castShadow receiveShadow>
      <cylinderGeometry args={[1, 1, 1, radialSegments]} />
    </instancedMesh>
  )
}

export function BoltedFlange({
  position,
  radius,
  axis = 'x',
  thickness = 0.13,
}: {
  position: Vec3
  radius: number
  axis?: 'x' | 'y' | 'z'
  thickness?: number
}) {
  const rotation = useMemo<Vec3>(
    () => axis === 'x' ? [0, 0, Math.PI / 2] : axis === 'z' ? [Math.PI / 2, 0, 0] : [0, 0, 0],
    [axis],
  )
  const bolts = useMemo(() => {
    const boltRadius = radius * 0.76
    return Array.from({ length: 8 }, (_, index) => {
      const angle = (index / 8) * Math.PI * 2
      const a = Math.cos(angle) * boltRadius
      const b = Math.sin(angle) * boltRadius
      const boltPosition: Vec3 = axis === 'x' ? [0, a, b] : axis === 'z' ? [a, b, 0] : [a, 0, b]
      return { position: boltPosition, radius: Math.max(0.025, radius * 0.055), length: thickness * 1.34, rotation }
    })
  }, [axis, radius, rotation, thickness])

  return (
    <group position={position}>
      <Cylinder position={[0, 0, 0]} radius={radius} length={thickness} material={metal.frameDark} rotation={rotation} radialSegments={32} />
      <InstancedCylinders placements={bolts} material={metal.casingLight} radialSegments={8} />
    </group>
  )
}

export function Box({
  position,
  size,
  material = metal.frame,
  rotation,
  castShadow = false,
  receiveShadow = false,
}: {
  position: Vec3
  size: Vec3
  material?: THREE.Material
  rotation?: Vec3
  castShadow?: boolean
  receiveShadow?: boolean
}) {
  return (
    <mesh
      position={position}
      rotation={rotation}
      material={material}
      scale={size} geometry={cube}
      castShadow={castShadow}
      receiveShadow={receiveShadow}
    >

    </mesh>
  )
}

export function Cylinder({
  position,
  radius,
  length,
  material = metal.casing,
  rotation = [0, 0, 0],
  radialSegments = 20,
}: {
  position: Vec3
  radius: number
  length: number
  material?: THREE.Material
  rotation?: Vec3
  radialSegments?: number
}) {
  return (
    <mesh position={position} rotation={rotation} scale={[radius, length, radius]} geometry={tube(radialSegments)} material={material} castShadow receiveShadow>
    </mesh>
  )
}

export function Member({
  from,
  to,
  width = 0.14,
  depth = width,
  material = metal.frame,
}: {
  from: Vec3
  to: Vec3
  width?: number
  depth?: number
  material?: THREE.Material
}) {
  const { position, quaternion, length } = useMemo(() => {
    const start = new THREE.Vector3(...from)
    const end = new THREE.Vector3(...to)
    const direction = end.clone().sub(start)
    return {
      position: start.add(end).multiplyScalar(0.5),
      quaternion: new THREE.Quaternion().setFromUnitVectors(
        new THREE.Vector3(0, 1, 0),
        direction.clone().normalize(),
      ),
      length: direction.length(),
    }
  }, [from, to])

  return (
    <mesh position={position} quaternion={quaternion} scale={[width, length, depth]} geometry={cube} material={material} castShadow receiveShadow>
    </mesh>
  )
}

export function InstancedMembers({
  placements,
  material = metal.frame,
}: {
  placements: MemberPlacement[]
  material?: THREE.Material
}) {
  const instances = useRef<THREE.InstancedMesh>(null)
  const transform = useMemo(() => new THREE.Object3D(), [])
  const up = useMemo(() => new THREE.Vector3(0, 1, 0), [])
  const instanceColor = useMemo(() => new THREE.Color(), [])

  useLayoutEffect(() => {
    const mesh = instances.current
    if (!mesh) return
    placements.forEach(({ from, to, width = 0.14, depth = width }, index) => {
      const start = new THREE.Vector3(...from)
      const end = new THREE.Vector3(...to)
      const direction = end.clone().sub(start)
      const length = direction.length()
      transform.position.copy(start).add(end).multiplyScalar(0.5)
      transform.quaternion.setFromUnitVectors(up, direction.normalize())
      transform.scale.set(width, length, depth)
      transform.updateMatrix()
      mesh.setMatrixAt(index, transform.matrix)
      const shade = instanceShade(index)
      mesh.setColorAt(index, instanceColor.setRGB(shade, shade, shade))
    })
    mesh.instanceMatrix.needsUpdate = true
    if (mesh.instanceColor) mesh.instanceColor.needsUpdate = true
    mesh.computeBoundingSphere()
  }, [placements, transform, up, instanceColor])

  if (placements.length === 0) return null
  return (
    <instancedMesh ref={instances} args={[undefined, undefined, placements.length]} material={material} castShadow receiveShadow>
      <boxGeometry args={[1, 1, 1]} />
    </instancedMesh>
  )
}

export function Pipe({
  points,
  radius = 0.16,
  material = metal.steam,
  segments = 28,
}: {
  points: Vec3[]
  radius?: number
  material?: THREE.Material
  segments?: number
}) {
  const curve = useMemo(
    () =>
      new THREE.CatmullRomCurve3(
        points.map((point) => new THREE.Vector3(...point)),
        false,
        'centripetal',
      ),
    [points],
  )

  return (
    <mesh material={material} castShadow receiveShadow>
      <tubeGeometry args={[curve, segments, radius, 10, false]} />
    </mesh>
  )
}

export function SelectionBounds({
  equipment,
  size,
  position = [0, 0, 0],
  visible,
}: {
  size: Vec3
  position?: Vec3
  visible: boolean
  equipment?: EquipmentId
}) {
  const palette = useContext(PlantPaletteContext)
  const markers = useContext(MarkerContext)
  const marker = equipment && markers[equipment]
  if (!visible && !marker) return null
  const color = marker === 'Trip' || marker === 'Critical' ? palette?.critical
    : marker === 'Warning' ? palette?.warning : marker ? palette?.neutral : palette?.selection
  return (
    <mesh position={position} raycast={() => {}}>
      <boxGeometry args={size} />
      <meshBasicMaterial color="#000000" transparent opacity={0} depthWrite={false} />
      <Edges raycast={() => {}} color={color ?? '#ffffff'} linewidth={marker ? 2.5 : 1.5} />
    </mesh>
  )
}

export function Foundation({
  position,
  size,
}: {
  position: Vec3
  size: Vec3
}) {
  return (
    <group position={position}>
      <Box position={[0, 0.16, 0]} size={size} material={metal.concrete} receiveShadow />
      <Box
        position={[0, 0.34, 0]}
        size={[size[0] * 0.96, 0.08, size[2] * 0.96]}
        material={metal.casingDark}
      />
    </group>
  )
}
