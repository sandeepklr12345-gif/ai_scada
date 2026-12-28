import type { EquipmentId, EquipmentSelection } from './equipment'

type Point = [number, number, number]
export type CameraHandle = { focus: (selection: EquipmentSelection | null, wide?: boolean) => void }
export const homeTarget: Point = [0, 8.4, -0.8]
export const homePosition: Point = [27, 26, 30]
const centres: Record<EquipmentId, Point> = {
  CoalHandlingSystem: [-13, 3, 0], CoalMill: [-10, 2, 0], BoilerSystem: [-3.5, 8, 0],
  Chimney: [-6.4, 17, -2.4], TurbineSystem: [6.2, 3, 0], Generator: [12.8, 3, 0],
  StepUpTransformer: [13, 3, 9.6], CondenserSystem: [4.8, 2, 3.9],
  FeedwaterSystem: [0.25, 1.75, 8.2], FeedwaterPump: [0.25, 1, 8.2],
  CoolingSystem: [11.2, 7, -9.5], ProcessPipes: [1, 5, 3],
}

export function centreOf({ id, instance }: EquipmentSelection): Point {
  const point = centres[id]
  if (instance === undefined || ![1, 2, 3].includes(instance)) return point
  if (id === 'CoalMill') return [point[0], point[1], (instance - 2) * 2.65]
  if (id === 'FeedwaterPump') return [[-1.9, 0.25, 2.4][instance - 1], point[1], point[2]]
  return point
}

export const progress = (elapsedMs: number, still: boolean) =>
  still ? 1 : 1 - (1 - Math.min(1, Math.max(0, elapsedMs / 380))) ** 3
