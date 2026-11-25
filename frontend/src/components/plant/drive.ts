/* How fast the 3D scene's parts move. Kept apart from the scene so a page can set it without loading three.js. */

// Unitless visual-only drives. They are animation multipliers, not plant readings. The historical replay uses these
// fixed ones; the simulated plant sets its own through setPlantDrive, so that a stopped plant stands still.
const VISUAL_ONLY_DRIVE = {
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
