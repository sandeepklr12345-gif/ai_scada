import { MeshStandardMaterial } from 'three'
import type { PlantPalette } from './palette'

const standard = (color: string, metalness = 0.06, roughness = 0.72) =>
  new MeshStandardMaterial({ color, metalness, roughness })

/* Neutral, slightly green-grey steel in the drawing-sheet ramp: grey by default, colour only where a line carries a
   fluid. The scene has no environment map (that would be a download from another site), so metalness stays low.
   The four fluid materials are retinted from the design tokens by tintFlows when the theme changes. */
export const metal = {
  frame: standard('#7F8580', 0.1, 0.7),
  frameDark: standard('#474C48', 0.1, 0.74),
  boilerFrame: standard('#6B716C', 0.1, 0.72),
  boilerFrameDark: standard('#4F544F', 0.1, 0.76),
  platform: standard('#626863', 0.04, 0.84),
  casing: standard('#8F958F', 0.12, 0.62),
  casingLight: standard('#BABFBA', 0.1, 0.6),
  casingDark: standard('#474C48', 0.14, 0.68),
  furnace: standard('#3B403C', 0.04, 0.86),
  furnaceDoor: standard('#626863', 0.08, 0.74),
  coal: standard('#191D1A', 0.04, 0.96),
  belt: standard('#242824', 0.04, 0.94),
  generator: standard('#A6ACA7', 0.12, 0.58),
  concrete: standard('#59605B', 0.02, 0.98),
  water: standard('#318BB3', 0.1, 0.55),
  waterReturn: standard('#318BB3', 0.1, 0.55),
  steam: standard('#C8533E', 0.1, 0.55),
  feedwater: standard('#B89358', 0.1, 0.6),
  gas: standard('#6C7670', 0.08, 0.74),
  tower: standard('#9DA39E', 0.02, 0.97),
  rail: standard('#929892', 0.1, 0.66),
}

/** Retint the fluid materials from the theme's flow tokens, and lighten the ground slab on the light sheet. */
export function tintFlows(palette: PlantPalette) {
  metal.steam.color.set(palette.steam)
  metal.feedwater.color.set(palette.feedwater)
  metal.water.color.set(palette.cooling)
  metal.waterReturn.color.set(palette.cooling)
  metal.concrete.color.set(palette.dark ? '#59605B' : '#A5ABA6')
}
