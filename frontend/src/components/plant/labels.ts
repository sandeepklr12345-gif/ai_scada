/** System names pinned over the 3D scene, with the point each one is pinned to. Names only: the scene shows no values,
    the numbers are in the inspector with their origin chips. Kept apart from the scene so the page can draw them without loading three.js. */
export const PLANT_LABELS: ReadonlyArray<{ text: string; position: readonly [number, number, number] }> = [
  { text: 'Coal', position: [-15.2, 6.6, 0] },
  { text: 'Coal mill', position: [-10, 4.55, 0] },
  { text: 'Boiler', position: [-3.5, 17.35, 0] },
  { text: 'Turbine', position: [6.2, 5.15, 0] },
  { text: 'Condenser', position: [4.8, 3.7, 3.9] },
  { text: 'Feedwater pump', position: [0.25, 3.25, 8.2] },
  { text: 'Generator', position: [12.8, 5.1, 0] },
  { text: 'Step-up transformer', position: [13, 7.2, 9.6] },
  { text: 'Cooling system', position: [11.2, 15.7, -9.5] },
]
