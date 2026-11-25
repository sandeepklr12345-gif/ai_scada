import { useMemo, useRef } from 'react'
import { useFrame } from '@react-three/fiber'
import * as THREE from 'three'
import { current, running } from './drive'
import type { DriveName } from './drive'
import type { Vec3 } from './industrial'

const MAX_DELTA = 0.1 // a hidden tab or a still scene must not make the parts jump

type FlowingParticlesProps = {
  points: Vec3[]
  color: string
  count?: number
  radius?: number
  speed?: number
  drive?: DriveName
  offset?: Vec3
  faceted?: boolean
}

export function FlowingParticles({
  points,
  color,
  count = 9,
  radius = 0.055,
  speed = 0.07,
  drive = 'steamFlow',
  offset = [0, 0, 0],
  faceted = false,
}: FlowingParticlesProps) {
  const instances = useRef<THREE.InstancedMesh>(null)
  const curve = useMemo(
    () => new THREE.CatmullRomCurve3(points.map((point) => new THREE.Vector3(...point)), false, 'centripetal'),
    [points],
  )
  const dummy = useMemo(() => new THREE.Object3D(), [])
  const sample = useMemo(() => new THREE.Vector3(), [])
  const tangent = useMemo(() => new THREE.Vector3(), [])
  const offsetVector = useMemo(() => new THREE.Vector3(...offset), [offset])
  const travelAxis = useMemo(() => new THREE.Vector3(0, 1, 0), [])

  const phase = useRef(0)
  useFrame((_, delta) => {
    const mesh = instances.current
    if (!mesh) return
    // The route speed remains a visual parameter. Keep a visible, steady transit
    // rate at the offline fallback so flow does not look frozen at low drive.
    const amount = Math.max(0, current[drive])
    phase.current += Math.min(delta, MAX_DELTA) * speed * running(amount) * (0.85 + amount * 0.55)
    const time = phase.current
    for (let i = 0; i < count; i += 1) {
      const progress = (i / count + time) % 1
      const point = curve.getPointAt(progress, sample).add(offsetVector)
      dummy.position.copy(point)
      const sizePulse = faceted ? 0.98 : 1.16
      dummy.scale.setScalar(radius * (sizePulse + 0.12 * Math.sin(progress * Math.PI * 2)))
      if (faceted) {
        dummy.rotation.set(time * 0.8 + i, time * 0.55 + i * 0.7, time * 0.65 + i * 0.4)
      } else {
        dummy.quaternion.setFromUnitVectors(travelAxis, curve.getTangentAt(progress, tangent))
      }
      dummy.updateMatrix()
      mesh.setMatrixAt(i, dummy.matrix)
    }
    mesh.instanceMatrix.needsUpdate = true
  })

  return (
    <instancedMesh ref={instances} args={[undefined, undefined, count]} frustumCulled={false}>
      {faceted ? <dodecahedronGeometry args={[1, 0]} /> : <capsuleGeometry args={[0.44, 1.8, 3, 7]} />}
      <meshBasicMaterial color={color} toneMapped={false} />
    </instancedMesh>
  )
}

export function RisingVapor({
  count = 7,
  height = 2,
  radius = 0.26,
  speed = 0.55,
  drive = 'boilerLoad',
  drift = [0.3, 0, 0.25],
}: {
  count?: number
  height?: number
  radius?: number
  speed?: number
  drive?: DriveName
  drift?: Vec3
}) {
  const instances = useRef<THREE.InstancedMesh>(null)
  const dummy = useMemo(() => new THREE.Object3D(), [])
  const puffColor = useMemo(() => new THREE.Color(), [])
  const texture = useMemo(() => createVaporTexture(), [])

  const age = useRef(0)
  useFrame(({ camera }, delta) => {
    const mesh = instances.current
    if (!mesh) return
    const on = running(current[drive])
    age.current += Math.min(delta, MAX_DELTA) * speed * Math.max(0.4, current[drive])
    const elapsed = age.current
    for (let i = 0; i < count; i += 1) {
      const phase = (i / count + elapsed * 0.36) % 1
      const turbulence = Math.sin(elapsed * 2.2 + i * 1.73)
      const sway = Math.sin(elapsed * 0.95 + i * 1.41)
      const spread = radius * (0.12 + phase * 0.8)
      dummy.position.set(
        drift[0] * phase + sway * spread + turbulence * radius * 0.2,
        phase * height + Math.sin(elapsed * 1.4 + i * 2.3) * height * 0.012,
        drift[2] * phase + Math.cos(elapsed * 0.74 + i * 1.17) * spread * 0.78,
      )
      dummy.quaternion.copy(camera.quaternion)
      dummy.rotation.z += sway * 0.055
      const irregular = 1 + turbulence * 0.08
      dummy.scale.set(
        on * radius * (0.92 + phase * 1.9) * irregular,
        on * radius * (1.5 + phase * 2.25) * (1 - turbulence * 0.035),
        1,
      )
      dummy.updateMatrix()
      mesh.setMatrixAt(i, dummy.matrix)
      const fade = Math.max(0.12, 0.78 - phase * 0.55 + Math.sin(elapsed + i) * 0.035)
      puffColor.setRGB(fade, fade, fade)
      mesh.setColorAt(i, puffColor)
    }
    mesh.instanceMatrix.needsUpdate = true
    if (mesh.instanceColor) mesh.instanceColor.needsUpdate = true
  })

  return (
    <instancedMesh ref={instances} args={[undefined, undefined, count]} frustumCulled={false}>
      <planeGeometry args={[1, 2]} />
      <meshBasicMaterial map={texture} color="#d5e0e3" transparent opacity={0.38} depthWrite={false} toneMapped={false} />
    </instancedMesh>
  )
}

function createVaporTexture() {
  const canvas = document.createElement('canvas')
  canvas.width = 128
  canvas.height = 192
  const context = canvas.getContext('2d')
  const texture = new THREE.CanvasTexture(canvas)
  texture.colorSpace = THREE.SRGBColorSpace
  texture.minFilter = THREE.LinearFilter
  texture.magFilter = THREE.LinearFilter
  if (!context) return texture

  let seed = 417
  const random = () => {
    seed = (seed * 1103515245 + 12345) & 0x7fffffff
    return seed / 0x7fffffff
  }
  context.fillStyle = '#fff'
  context.filter = 'blur(15px)'
  for (let i = 0; i < 18; i += 1) {
    const x = 30 + random() * 68
    const y = 24 + random() * 145
    const rx = 14 + random() * 27
    const ry = 14 + random() * 25
    context.beginPath()
    context.ellipse(x, y, rx, ry, (random() - 0.5) * 0.8, 0, Math.PI * 2)
    context.fill()
  }
  context.filter = 'blur(5px)'
  context.globalAlpha = 0.5
  for (let i = 0; i < 9; i += 1) {
    const x = 32 + random() * 64
    const y = 28 + random() * 136
    context.beginPath()
    context.ellipse(x, y, 8 + random() * 16, 11 + random() * 20, random(), 0, Math.PI * 2)
    context.fill()
  }
  context.globalAlpha = 1
  context.filter = 'none'
  context.globalCompositeOperation = 'destination-in'
  const fade = context.createLinearGradient(0, 0, 0, canvas.height)
  fade.addColorStop(0, 'rgba(255,255,255,0)')
  fade.addColorStop(0.16, 'rgba(255,255,255,0.72)')
  fade.addColorStop(0.78, 'rgba(255,255,255,0.92)')
  fade.addColorStop(1, 'rgba(255,255,255,0)')
  context.fillStyle = fade
  context.fillRect(0, 0, canvas.width, canvas.height)
  texture.needsUpdate = true
  return texture
}

function createFlameTexture(seed: number, core = false) {
  const canvas = document.createElement('canvas')
  canvas.width = 96
  canvas.height = 144
  const context = canvas.getContext('2d')
  const texture = new THREE.CanvasTexture(canvas)
  texture.colorSpace = THREE.SRGBColorSpace
  texture.minFilter = THREE.LinearFilter
  texture.magFilter = THREE.LinearFilter
  if (!context) return texture

  let state = seed >>> 0
  const random = () => {
    state = (state * 1664525 + 1013904223) >>> 0
    return state / 4294967296
  }
  const tongues = core ? 2 : 4
  context.globalCompositeOperation = 'lighter'
  context.shadowBlur = core ? 8 : 13
  context.shadowColor = core ? '#fff1a1' : '#ff531b'

  for (let i = 0; i < tongues; i += 1) {
    const width = (core ? 13 : 22) + random() * (core ? 10 : 18)
    const height = 64 + random() * (core ? 42 : 68)
    const center = 16 + random() * 64
    const tip = center + (random() - 0.5) * width * 0.9
    const baseY = 142 + random() * 2
    const tipY = baseY - height
    const gradient = context.createLinearGradient(center, baseY, tip, tipY)
    if (core) {
      gradient.addColorStop(0, 'rgba(255,255,224,0.96)')
      gradient.addColorStop(0.28, 'rgba(255,239,157,0.95)')
      gradient.addColorStop(0.68, 'rgba(255,182,58,0.74)')
      gradient.addColorStop(1, 'rgba(255,171,35,0)')
    } else {
      gradient.addColorStop(0, 'rgba(255,222,122,0.78)')
      gradient.addColorStop(0.25, 'rgba(255,174,54,0.9)')
      gradient.addColorStop(0.65, 'rgba(255,86,24,0.76)')
      gradient.addColorStop(1, 'rgba(216,41,12,0)')
    }
    context.fillStyle = gradient
    context.beginPath()
    context.moveTo(center - width * 0.55, baseY)
    context.bezierCurveTo(center - width * 0.78, baseY - height * 0.28, tip - width * 0.56, tipY + height * 0.17, tip, tipY)
    context.bezierCurveTo(tip + width * 0.42, tipY + height * 0.2, center + width * 0.82, baseY - height * 0.31, center + width * 0.55, baseY)
    context.closePath()
    context.fill()
  }

  texture.needsUpdate = true
  return texture
}

export function BurnerFlames({ drive = 0.55 }: { drive?: number }) {
  const flames = useRef<Array<THREE.Sprite | null>>([])
  const licks = useRef<Array<THREE.Sprite | null>>([])
  const cores = useRef<Array<THREE.Sprite | null>>([])
  const halos = useRef<Array<THREE.MeshBasicMaterial | null>>([])
  const outerTextures = useMemo(() => [createFlameTexture(17), createFlameTexture(83), createFlameTexture(149)], [])
  const coreTextures = useMemo(() => [createFlameTexture(29, true), createFlameTexture(101, true), createFlameTexture(197, true)], [])

  useFrame(({ clock }) => {
    const t = clock.elapsedTime * (0.85 + drive * 0.5)
    flames.current.forEach((flame, index) => {
      if (!flame) return
      const wave = Math.sin(t * (7.2 + index * 0.13) + index * 1.9)
      const flutter = Math.sin(t * (12.1 + index * 0.27) + index * 0.83)
      flame.scale.set(0.37 * (0.92 + wave * 0.07), 0.64 * (0.9 + flutter * 0.08 + drive * 0.08), 1)
      flame.position.x = Math.sin(t * 3.2 + index * 1.7) * 0.018
      flame.position.y = Math.sin(t * 6.1 + index * 0.9) * 0.014
      flame.material.opacity = 0.62 + drive * 0.09 + 0.07 * Math.sin(t * 5.6 + index * 1.2)
      flame.material.rotation = Math.sin(t * 3.8 + index * 1.7) * 0.035
    })
    licks.current.forEach((lick, index) => {
      if (!lick) return
      const wave = Math.sin(t * 8.4 + index * 1.31)
      const flutter = Math.sin(t * 13.7 + index * 0.77)
      lick.scale.set(0.2 * (0.92 + wave * 0.12), 0.42 * (0.88 + flutter * 0.1), 1)
      lick.position.x = (index % 2 === 0 ? -1 : 1) * (0.06 + wave * 0.018)
      lick.position.y = 0.035 + flutter * 0.024
      lick.material.opacity = 0.24 + drive * 0.05 + 0.035 * wave
      lick.material.rotation = Math.sin(t * 4.8 + index) * 0.05
    })
    cores.current.forEach((core, index) => {
      if (!core) return
      const pulse = Math.sin(t * 8.7 + index * 2.1)
      core.scale.set(0.18 * (0.9 + pulse * 0.08), 0.42 * (0.92 + pulse * 0.07), 1)
      core.material.opacity = 0.53 + drive * 0.1 + pulse * 0.08
    })
    halos.current.forEach((material, index) => {
      if (material) material.opacity = 0.16 + (0.035 + drive * 0.025) * (0.5 + 0.5 * Math.sin(t * 4.7 + index * 1.6))
    })
  })

  return (
    <group name="VisualOnlyFurnaceCombustion">
      {[-1.12, 0, 1.12].map((x, index) => (
        <group key={x} position={[x, 5.1, 2.965]}>
          <mesh position={[0, 0, 0.012]}>
          <planeGeometry args={[0.4, 0.66]} />
            <meshBasicMaterial
              ref={(material) => { halos.current[index] = material }}
              color="#ff4b10"
              transparent
              opacity={0.19}
              depthWrite={false}
              toneMapped={false}
            />
          </mesh>
          <sprite
            ref={(sprite) => { flames.current[index] = sprite }}
            position={[(index - 1) * 0.025, 0, 0.035]}
            scale={[0.37, 0.64, 1]}
          >
            <spriteMaterial map={outerTextures[index]} transparent opacity={0.67} depthWrite={false} blending={THREE.AdditiveBlending} toneMapped={false} />
          </sprite>
          <sprite
            ref={(sprite) => { licks.current[index * 2] = sprite }}
            position={[-0.06, 0.035, 0.039]}
            scale={[0.2, 0.42, 1]}
          >
            <spriteMaterial map={outerTextures[(index + 1) % outerTextures.length]} transparent opacity={0.28} depthWrite={false} blending={THREE.AdditiveBlending} toneMapped={false} />
          </sprite>
          <sprite
            ref={(sprite) => { licks.current[index * 2 + 1] = sprite }}
            position={[0.06, 0.035, 0.04]}
            scale={[0.2, 0.42, 1]}
          >
            <spriteMaterial map={outerTextures[(index + 2) % outerTextures.length]} transparent opacity={0.28} depthWrite={false} blending={THREE.AdditiveBlending} toneMapped={false} />
          </sprite>
          <sprite
            ref={(sprite) => { cores.current[index] = sprite }}
            position={[(index - 1) * -0.018, -0.11, 0.045]}
            scale={[0.18, 0.42, 1]}
          >
            <spriteMaterial map={coreTextures[index]} transparent opacity={0.65} depthWrite={false} blending={THREE.AdditiveBlending} toneMapped={false} />
          </sprite>
        </group>
      ))}
    </group>
  )
}

function createFireboxTexture(seed = 8017) {
  const canvas = document.createElement('canvas')
  canvas.width = 96
  canvas.height = 144
  const context = canvas.getContext('2d')
  const texture = new THREE.CanvasTexture(canvas)
  texture.colorSpace = THREE.SRGBColorSpace
  texture.minFilter = THREE.LinearMipmapLinearFilter
  texture.magFilter = THREE.LinearFilter
  if (!context) return texture

  const random = () => {
    seed = (seed * 1664525 + 1013904223) >>> 0
    return seed / 4294967296
  }

  context.globalCompositeOperation = 'lighter'
  context.shadowBlur = 8
  context.shadowColor = '#ff5a12'
  for (let index = 0; index < 5; index += 1) {
    const baseX = 10 + index * 18 + (random() - 0.5) * 8
    const tipX = baseX + (random() - 0.5) * 17
    const width = 10 + random() * 9
    const height = 58 + random() * 62
    const tipY = canvas.height - height
    const gradient = context.createLinearGradient(baseX, canvas.height, tipX, tipY)
    gradient.addColorStop(0, 'rgba(255,241,153,0.96)')
    gradient.addColorStop(0.18, 'rgba(255,190,57,0.95)')
    gradient.addColorStop(0.52, 'rgba(255,104,24,0.86)')
    gradient.addColorStop(0.82, 'rgba(224,46,8,0.54)')
    gradient.addColorStop(1, 'rgba(213,35,4,0)')
    context.fillStyle = gradient
    context.beginPath()
    context.moveTo(baseX - width * 0.55, canvas.height)
    context.bezierCurveTo(baseX - width * 0.9, canvas.height - height * 0.28, tipX - width * 0.8, tipY + height * 0.18, tipX, tipY)
    context.bezierCurveTo(tipX + width * 0.65, tipY + height * 0.25, baseX + width * 0.85, canvas.height - height * 0.28, baseX + width * 0.55, canvas.height)
    context.closePath()
    context.fill()
  }
  context.shadowBlur = 0
  context.globalCompositeOperation = 'source-over'
  texture.needsUpdate = true
  return texture
}

export function FireboxGlow() {
  const group = useRef<THREE.Group>(null)
  const age = useRef(0)
  const flameTextures = useMemo(
    () => [createFireboxTexture(8017), createFireboxTexture(12931), createFireboxTexture(25403)],
    [],
  )
  const fireMaterials = useRef<Array<THREE.MeshStandardMaterial | null>>([])
  const coreMaterials = useRef<Array<THREE.MeshStandardMaterial | null>>([])
  const lickMaterials = useRef<Array<THREE.MeshStandardMaterial | null>>([])
  const lights = useRef<Array<THREE.PointLight | null>>([])
  const flames = useRef<Array<THREE.Mesh | null>>([])
  const hotCores = useRef<Array<THREE.Mesh | null>>([])
  const flameLicks = useRef<Array<THREE.Mesh | null>>([])

  useFrame((_, delta) => {
    const drive = current.boilerLoad
    if (group.current) group.current.visible = drive > 0.02
    age.current += Math.min(delta, MAX_DELTA) * (0.9 + drive * 0.22)
    const time = age.current
    for (let index = 0; index < 3; index += 1) {
      const flicker =
        Math.sin(time * 5.1 + index * 1.7) * 0.5 +
        Math.sin(time * 8.3 + index * 2.4) * 0.32 +
        Math.sin(time * 12.7 + index * 0.8) * 0.18
      if (fireMaterials.current[index]) {
        fireMaterials.current[index]!.emissiveIntensity = 1.85 + drive * 0.68 + flicker * 0.48
      }
      if (coreMaterials.current[index]) {
        coreMaterials.current[index]!.emissiveIntensity = 2.2 + drive * 0.55 + flicker * 0.36
      }
      if (lights.current[index]) {
        lights.current[index]!.intensity = 2.15 + drive * 0.76 + flicker * 0.52
      }
      const flame = flames.current[index]
      if (flame) {
        flame.scale.set(1 + flicker * 0.1, 1 + flicker * 0.12, 1)
        flame.position.x = Math.sin(time * 3.2 + index * 1.6) * 0.035
        flame.position.y = Math.sin(time * 5.4 + index * 1.1) * 0.018
        flame.rotation.z = Math.sin(time * 2.8 + index * 1.6) * 0.055
      }
      const hotCore = hotCores.current[index]
      if (hotCore) {
        hotCore.scale.set(1 + flicker * 0.14, 1 + flicker * 0.12, 1)
        hotCore.position.x = Math.sin(time * 4.1 + index) * 0.028
        hotCore.position.y = -0.04 + Math.sin(time * 6.2 + index * 1.4) * 0.024
      }
    }
    flameLicks.current.forEach((lick, index) => {
      if (!lick) return
      const wave = Math.sin(time * (7.1 + (index % 3) * 0.55) + index * 1.7)
      const flutter = Math.sin(time * (11.4 + index * 0.23) + index * 0.9)
      const side = index % 2 === 0 ? -1 : 1
      lick.scale.set(1 + wave * 0.18, 1 + flutter * 0.2, 1)
      lick.position.x = side * (0.145 + wave * 0.022)
      lick.position.y = 0.06 + flutter * 0.04
      lick.rotation.z = side * (0.1 + wave * 0.085)
      const material = lickMaterials.current[index]
      if (material) {
        material.opacity = 0.68 + wave * 0.12
        material.emissiveIntensity = 1.7 + drive * 0.48 + flutter * 0.32
      }
    })
  })

  return (
    <group ref={group} name="VisualOnlyFireboxGlow">
      {[-1.12, 0, 1.12].map((x, index) => (
        <group key={x} position={[x, 5.1, 2.69]}>
          <mesh ref={(flame) => { flames.current[index] = flame }} position={[0, 0, 0.005]}>
            <planeGeometry args={[0.58, 0.94]} />
            <meshStandardMaterial
              ref={(material) => { fireMaterials.current[index] = material }}
              map={flameTextures[index]}
              emissiveMap={flameTextures[index]}
              color="#fff0c4"
              emissive="#ff5a12"
              emissiveIntensity={2.05}
              roughness={0.92}
              metalness={0}
              transparent
              opacity={0.95}
              depthWrite={false}
              side={THREE.DoubleSide}
              toneMapped={false}
            />
          </mesh>
          {[-1, 1].map((side, lickIndex) => {
            const materialIndex = index * 2 + lickIndex
            return (
              <mesh
                key={`flame-lick-${side}`}
                ref={(lick) => { flameLicks.current[materialIndex] = lick }}
                position={[side * 0.145, 0.06, 0.019 + lickIndex * 0.001]}
                rotation={[0, 0, side * 0.1]}
              >
                <planeGeometry args={[0.19, 0.5]} />
                <meshStandardMaterial
                  ref={(material) => { lickMaterials.current[materialIndex] = material }}
                  map={flameTextures[index]}
                  emissiveMap={flameTextures[index]}
                  color="#ff9a3e"
                  emissive="#ff5713"
                  emissiveIntensity={1.9}
                  roughness={0.92}
                  metalness={0}
                  transparent
                  opacity={0.72}
                  depthWrite={false}
                  side={THREE.DoubleSide}
                  toneMapped={false}
                />
              </mesh>
            )
          })}
          <mesh ref={(core) => { hotCores.current[index] = core }} position={[0, -0.04, 0.012]}>
            <planeGeometry args={[0.25, 0.72]} />
            <meshStandardMaterial
              ref={(material) => { coreMaterials.current[index] = material }}
              map={flameTextures[index]}
              emissiveMap={flameTextures[index]}
              color="#fff0bb"
              emissive="#ffc538"
              emissiveIntensity={2.4}
              roughness={0.9}
              metalness={0}
              transparent
              opacity={0.92}
              depthWrite={false}
              side={THREE.DoubleSide}
              toneMapped={false}
            />
          </mesh>
          <pointLight
            ref={(light) => { lights.current[index] = light }}
            position={[0, 0, 0.12]}
            color="#ff7a2d"
            intensity={1.8}
            distance={3.9}
            decay={2}
          />
        </group>
      ))}
    </group>
  )
}

export function RotatingPumpCoupling({ drive = 'feedwaterFlow' }: { drive?: DriveName }) {
  const rotor = useRef<THREE.Group>(null)
  useFrame((_, delta) => {
    if (rotor.current) rotor.current.rotation.x += delta * running(current[drive]) * (1.8 + current[drive] * 1.5)
  })

  return (
    <group ref={rotor} position={[1.22, 0.72, 0]} name="VisualOnlyPumpCoupling">
      <mesh rotation={[0, 0, Math.PI / 2]}>
        <cylinderGeometry args={[0.2, 0.2, 0.08, 16]} />
        <meshStandardMaterial color="#7F8580" metalness={0.1} roughness={0.6} />
      </mesh>
      {[0, 1, 2, 3].map((blade) => (
        <mesh key={blade} position={[0, Math.cos((blade * Math.PI) / 2) * 0.12, Math.sin((blade * Math.PI) / 2) * 0.12]} rotation={[(blade * Math.PI) / 2, 0, 0]}>
          <boxGeometry args={[0.045, 0.25, 0.045]} />
          <meshStandardMaterial color="#BABFBA" metalness={0.1} roughness={0.6} />
        </mesh>
      ))}
    </group>
  )
}
