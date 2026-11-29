import { metal } from './industrial'
import type { PlantPalette } from './palette'

/** Retint the fluid materials from the theme's flow tokens, and lighten the ground slab on the light sheet. */
export function tintFlows(palette: PlantPalette) {
  metal.steam.color.set(palette.steam)
  metal.feedwater.color.set(palette.feedwater)
  metal.water.color.set(palette.cooling)
  metal.waterReturn.color.set(palette.cooling)
  metal.concrete.color.set(palette.dark ? '#59605B' : '#A5ABA6')
}
