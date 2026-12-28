import { DataTexture, MeshStandardMaterial, RepeatWrapping } from 'three'
import type { PlantPalette } from './palette'

const standard = (color: string, metalness = 0.06, roughness = 0.72) =>
  new MeshStandardMaterial({ color, metalness, roughness })

// Seeded mill grain modulates roughness only. The process colours remain theme-owned.
function finish(color: string, metalness: number, roughness: number, brushed = false) {
  const mat = standard(color, metalness, roughness)
  const bytes = new Uint8Array(64 * 64 * 4)
  let seed = 1597
  for (let i = 0; i < bytes.length; i += 4) {
    seed = Math.imul(seed, 1664525) + 1013904223
    bytes[i + 1] = 210 + (seed >>> 0) % 46
  }
  const grain = new DataTexture(bytes, 64, 64)
  grain.wrapS = grain.wrapT = RepeatWrapping
  grain.repeat.set(brushed ? 0.25 : 3, 3)
  grain.needsUpdate = true
  mat.roughnessMap = grain
  return mat
}

export const metal = {
  ceramic: standard('#d4e5e5', 0, 0.21),
  copper: standard('#cd7847', 0.9, 0.34),
  jacket: finish('#cad3d7', 0.75, 0.44, true),
  asphalt: finish('#424e56', 0, 0.99),
  frame: finish('#879bab', 0.72, 0.61),
  frameDark: standard('#474C48', 0.1, 0.74),
  boilerFrame: finish('#71869a', 0.68, 0.58),
  boilerFrameDark: standard('#4F544F', 0.1, 0.76),
  platform: standard('#626863', 0.04, 0.84),
  casing: standard('#8F958F', 0.12, 0.62),
  casingLight: finish('#d4dde0', 0.79, 0.42, true),
  casingDark: standard('#474C48', 0.14, 0.68),
  furnace: standard('#3B403C', 0.04, 0.86),
  furnaceDoor: standard('#626863', 0.08, 0.74),
  coal: standard('#191D1A', 0.04, 0.96),
  belt: standard('#242824', 0.04, 0.94),
  generator: standard('#408683', 0.22, 0.39),
  concrete: standard('#59605B', 0.02, 0.98),
  water: standard('#318BB3', 0.1, 0.55),
  waterReturn: standard('#318BB3', 0.1, 0.55),
  steam: standard('#C8533E', 0.1, 0.55),
  feedwater: standard('#B89358', 0.1, 0.6),
  gas: standard('#6C7670', 0.08, 0.74),
  tower: finish('#b7b9b7', 0, 0.97),
  rail: finish('#c6cfd3', 0.81, 0.52, true),
}

/** Retint the fluid materials from the theme's flow tokens, and lighten the ground slab on the light sheet. */
export function tintFlows(palette: PlantPalette) {
  metal.steam.color.set(palette.steam)
  metal.feedwater.color.set(palette.feedwater)
  metal.water.color.set(palette.cooling)
  metal.waterReturn.color.set(palette.cooling)
  metal.concrete.color.set(palette.dark ? '#59605B' : '#A5ABA6')
}
