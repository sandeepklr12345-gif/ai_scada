import type { EquipmentId } from './equipment'

/** System names pinned over the 3D scene, with the point each one is pinned to. Names only: the scene shows no values,
    the numbers are in the inspector with their origin chips. Kept apart from the scene so the page can draw them without loading three.js. */
export const PLANT_LABELS: ReadonlyArray<{ id: EquipmentId; text: string; major?: boolean; position: readonly [number, number, number] }> = [
  { id: 'CoalHandlingSystem', text: 'Coal', position: [-15.2, 6.6, 0] },
  { id: 'CoalMill', text: 'Coal mill', position: [-10, 4.55, 0] },
  { id: 'BoilerSystem', major: true, text: 'Boiler', position: [-3.5, 17.35, 0] },
  { id: 'TurbineSystem', major: true, text: 'Turbine', position: [6.2, 5.15, 0] },
  { id: 'CondenserSystem', text: 'Condenser', position: [4.8, 3.7, 3.9] },
  { id: 'FeedwaterPump', text: 'Feedwater pump', position: [0.25, 3.25, 8.2] },
  { id: 'Generator', major: true, text: 'Generator', position: [12.8, 5.1, 0] },
  { id: 'StepUpTransformer', major: true, text: 'Step-up transformer', position: [13, 7.2, 9.6] },
  { id: 'CoolingSystem', text: 'Cooling system', position: [11.2, 15.7, -9.5] },
  { id: 'Chimney', text: 'Chimney', position: [-6.4, 21, -2.4] },
  { id: 'FeedwaterSystem', text: 'Feedwater', position: [0.25, 2, 8.2] },
  { id: 'ProcessPipes', text: 'Process pipes', position: [1, 5, 3] },
]

export type LabelBox = { x: number; y: number; w: number; h: number }

// Boxes use screen coordinates with a centred anchor. Reserve space for the selected machine first.
export function fits(box: LabelBox, placed: LabelBox[], width: number, height: number) {
  const { x, y, w, h } = box
  return w > 0 && h > 0 && x >= w / 2 && x <= width - w / 2 && y >= h / 2 && y <= height - h / 2 &&
    placed.every(b => Math.abs(b.x - x) >= (b.w + w) / 2 + 6 || Math.abs(b.y - y) >= (b.h + h) / 2 + 6)
}

type NodeRef = { name: string; parent: NodeRef | null }

/** Resolve a mesh via the named groups used by PlantModel, including a numbered pump or mill. */
export function equipmentAt(node: NodeRef | null): EquipmentId | null {
  while (node) {
    const name = node.name.replace(/^(CoalMill|FeedwaterPump)-[1-3]$/, '$1')
    const match = PLANT_LABELS.find(label => label.id === name)
    if (match) return match.id
    node = node.parent
  }
  return null
}
