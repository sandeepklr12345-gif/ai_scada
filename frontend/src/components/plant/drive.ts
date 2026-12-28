/* How fast the 3D scene's parts move. Kept apart from the scene so a page can set it without loading three.js. */

// Unitless visual-only drives. They are animation multipliers, not plant readings. The historical replay uses these
// fixed ones; the simulated plant sets its own through setPlantDrive, so that a stopped plant stands still.
const VISUAL_ONLY_DRIVE = {
  electrical: 0,
  boilerLoad: 0.55,
  steamFlow: 0.52,
  turbineSpeed: 0.7,
  feedwaterFlow: 0.48,
  coalFlow: 0.42,
  coolingFlow: 0.4,
}
export type DriveName = keyof typeof VISUAL_ONLY_DRIVE
export type PlantDrive = Record<DriveName, number>

// Read by every moving part on every frame, so a new value needs no new render of the scene.
export const current: PlantDrive = { ...VISUAL_ONLY_DRIVE }
export function setPlantDrive(values: PlantDrive | null): void {
  Object.assign(current, values ?? VISUAL_ONLY_DRIVE)
}

/** 1 for anything clearly flowing, falling to 0 as it stops. */
export const running = (drive: number): number => Math.min(1, Math.max(0, drive) / 0.1)
/** The shaft's turning rate: 3.14 at the replay's fixed drive, 0 when it stands still. */
export const rotorRate = (): number => (Math.max(0, current.turbineSpeed) / VISUAL_ONLY_DRIVE.turbineSpeed) * 3.14

/* The step-up transformer's cooler groups, 1 while a group gives its running signal and 0 otherwise. Only the simulated
   plant sets them: the historical replay has no transformer data, so there its fans stand still. A group commanded but
   not running stands still too: that is the fault a cooler that fails to run shows. */
export const COOLER_GROUPS = 4
export const transformerReadings = { level: 0, accessSpillScale: 0, wet: false, hot: false, available: false }
export const transformerUpdates = new EventTarget()
export function setTransformerReadings(tags?: Record<string, number>) {
  const mass = tags?.gt_access_area_oil_kg ?? 0
  // Illustrative footprint: area grows with mass until the marker fills the access strip.
  const accessSpillScale = Number.isFinite(mass) ? Math.sqrt(Math.min(1, Math.max(0, mass))) : 0
  Object.assign(transformerReadings, {
    accessSpillScale,
    available: Number.isFinite(tags?.gt_oil_level_pct),
    level: Math.min(1, Math.max(0, (tags?.gt_oil_level_pct ?? 0) / 100)),
    wet: tags?.gt_tray_wet === 1,
    hot: (tags?.gt_top_oil_c ?? 0) > 90 || (tags?.gt_winding_c ?? 0) > 110,
  })
  transformerUpdates.dispatchEvent(new Event('change'))
}
export const coolerFans: number[] = Array.from({ length: COOLER_GROUPS }, () => 0)
export function setCoolerFans(runningGroups: readonly boolean[] | null): void {
  for (let g = 0; g < COOLER_GROUPS; g += 1) coolerFans[g] = runningGroups?.[g] ? 1 : 0
}
