import type { Markers } from '../../sim/equipmentSignals'
import { createContext, useEffect, useState } from 'react'

/** Colours the 3D scene takes from the design tokens, so it follows the theme toggle. Read from the CSS variables,
    never written out here: tokens.json stays the one source. */
export type PlantPalette = {
  dark: boolean
  background: string
  gridCell: string
  gridSection: string
  warning: string
  critical: string
  neutral: string
  selection: string
  steam: string
  feedwater: string
  cooling: string
}

/** Used only when a variable cannot be read (no stylesheet): a neutral grey, never a made-up brand colour. */
const UNREADABLE = '#808080'

export function readPalette(): PlantPalette {
  const root = document.documentElement
  const style = getComputedStyle(root)
  const token = (name: string) => style.getPropertyValue(name).trim() || UNREADABLE
  return {
    dark: root.dataset.theme !== 'light',
    background: token('--color-surface-inset'),
    gridCell: token('--color-border-subtle'),
    gridSection: token('--color-border-default'),
    warning: token('--color-severity-l2-border'),
    critical: token('--color-severity-l3-border'),
    neutral: token('--color-text-primary'),
    selection: token('--color-border-focus'),
    steam: token('--color-flow-steam'),
    feedwater: token('--color-flow-feedwater'),
    cooling: token('--color-flow-cooling'),
  }
}

/** The palette, read again whenever the theme attribute on the page changes. */
export function usePlantPalette(): PlantPalette {
  const [palette, setPalette] = useState(readPalette)
  useEffect(() => {
    const observer = new MutationObserver(() => setPalette(readPalette()))
    observer.observe(document.documentElement, { attributes: true, attributeFilter: ['data-theme'] })
    return () => observer.disconnect()
  }, [])
  return palette
}

/** React context does not cross into the canvas on its own, so the scene provides this from inside it. */
export const PlantPaletteContext = createContext<PlantPalette | null>(null)

export const MarkerContext = createContext<Markers>({})
