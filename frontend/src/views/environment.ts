import { useSyncExternalStore } from 'react'

/** Whether this browser can make a WebGL context at all. Checked once; the 3D view falls back to the drawing without it. */
let webgl: boolean | undefined
export function webglAvailable(): boolean {
  if (webgl === undefined) {
    try {
      const canvas = document.createElement('canvas')
      webgl = Boolean(canvas.getContext('webgl2') ?? canvas.getContext('webgl'))
    } catch {
      webgl = false
    }
  }
  return webgl
}

const QUERY = '(prefers-reduced-motion: reduce)'
const subscribe = (notify: () => void) => {
  const list = window.matchMedia(QUERY)
  list.addEventListener('change', notify)
  return () => list.removeEventListener('change', notify)
}
/** True when the person asked the system for less motion. */
export const useReducedMotion = (): boolean => useSyncExternalStore(subscribe, () => window.matchMedia(QUERY).matches, () => false)

export type PlantMode = '3d' | 'drawing' | 'list'
const KEY = 'ai-scada-plant-view'

/** The remembered way of looking at the plant. Storage may be blocked, so every access is guarded. */
export function savedMode(): PlantMode | null {
  try {
    const value = window.localStorage.getItem(KEY)
    return value === '3d' || value === 'drawing' || value === 'list' ? value : null
  } catch {
    return null
  }
}

export function saveMode(mode: PlantMode): void {
  try {
    window.localStorage.setItem(KEY, mode)
  } catch {
    /* the page works without the remembered choice */
  }
}
