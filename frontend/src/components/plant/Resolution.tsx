import { useFrame, useThree } from '@react-three/fiber'
import { useEffect, useRef } from 'react'

export type Quality = 'Auto' | 'Low' | 'High'

export function Resolution({ quality, still }: { quality: Quality; still: boolean }) {
  const setDpr = useThree(s => s.setDpr)
  const sample = useRef({ frames: 0, seconds: 0, ratio: 1 })
  useEffect(() => {
    const ratio = quality === 'High' ? Math.min(window.devicePixelRatio, 1.25) : quality === 'Low' ? 0.75 : 1
    sample.current = { frames: 0, seconds: 0, ratio }
    setDpr(ratio)
  }, [quality, setDpr, still])
  useFrame((_, dt) => {
    if (still || quality !== 'Auto' || dt > 0.5 || document.hidden) return
    const s = sample.current
    s.frames++
    s.seconds += dt
    if (s.seconds < 2) return
    const fps = s.frames / s.seconds
    const next = fps < 42 ? Math.max(0.7, s.ratio - 0.1) : fps > 57 ? Math.min(1, s.ratio + 0.1) : s.ratio
    s.frames = s.seconds = 0
    if (Math.abs(next - s.ratio) > 0.01) setDpr(s.ratio = next)
  })
  return null
}
