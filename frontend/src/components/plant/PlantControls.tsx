import { useEffect, useImperativeHandle, useRef } from 'react'
import type { Ref } from 'react'
import { useFrame, useThree } from '@react-three/fiber'
import { OrbitControls } from '@react-three/drei'
import { Vector3 } from 'three'
import type { OrbitControls as OrbitControlsImpl } from 'three-stdlib'
import type { CameraHandle } from './focus'
import { centreOf, homePosition, homeTarget, progress } from './focus'

type CameraProps = { cameraHandle?: Ref<CameraHandle>; still?: boolean }

export function PlantControls({ gridFocus, cameraHandle, still = false }: CameraProps & { gridFocus: boolean }) {
  const controls = useRef<OrbitControlsImpl>(null)
  const { gl, camera, invalidate } = useThree()
  const flight = useRef<((now: number) => boolean) | null>(null)
  const cancel = () => { flight.current = null }

  // Only explicit button presses start camera travel. Telemetry changes never reapply a pose.
  useImperativeHandle(cameraHandle, () => ({
    focus(selection, wide = false) {
      const orbit = controls.current
      if (!orbit) return
      const from = camera.position.clone()
      const start = orbit.target.clone()
      const target = new Vector3(...(selection ? centreOf(selection) : homeTarget))
      const end = selection
        ? from.clone().sub(start).setLength(26).add(target)
        : new Vector3(...homePosition)
      if (wide) end.sub(target).setLength(63).add(target)
      const began = performance.now()
      const move = (now: number) => {
        const t = progress(now - began, still)
        orbit.target.lerpVectors(start, target, t)
        camera.position.lerpVectors(from, end, t)
        orbit.update()
        return t < 1
      }
      flight.current = move(began) ? move : null
      invalidate()
    },
  }), [camera, invalidate, still])
  useFrame(() => {
    if (flight.current && !flight.current(performance.now())) cancel()
  })
  useEffect(() => {
    if (still) cancel()
    function escape(event: KeyboardEvent) {
      if (event.key !== 'Escape' || !flight.current) return
      cancel()
      event.preventDefault()
      event.stopPropagation()
    }
    const canvas = gl.domElement
    window.addEventListener('keydown', escape, true)
    canvas.addEventListener('pointerdown', cancel, true)
    return () => {
      window.removeEventListener('keydown', escape, true)
      canvas.removeEventListener('pointerdown', cancel, true)
    }
  }, [gl, still])

  useEffect(() => {
    const handleWheel = (event: WheelEvent) => {
      if (!event.ctrlKey && !event.metaKey) return
      cancel()
      event.preventDefault()
      const factor = Math.pow(1.12, Math.min(3, Math.abs(event.deltaY) / 120))
      if (event.deltaY > 0) controls.current?.dollyOut(factor)
      else if (event.deltaY < 0) controls.current?.dollyIn(factor)
      controls.current?.update()
    }

    const canvas = gl.domElement
    canvas.addEventListener('wheel', handleWheel, { passive: false })
    return () => canvas.removeEventListener('wheel', handleWheel)
  }, [gl])

  return (
    <OrbitControls
      ref={controls}
      makeDefault
      target={gridFocus ? [32, 3.6, 9.6] : homeTarget}
      enableDamping={!still}
      dampingFactor={0.08}
      enableRotate
      enablePan
      enableZoom={false}
      minDistance={24}
      maxDistance={78}
      minPolarAngle={0.18}
      maxPolarAngle={Math.PI / 2 - 0.035}
    />
  )
}
