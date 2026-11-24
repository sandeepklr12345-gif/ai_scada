/** System names pinned over the 3D scene, with the point each one is pinned to. Names only: the scene shows no values,
    the numbers are in the inspector with their origin chips. Kept apart from the scene so the page can draw them without loading three.js. */
export const PLANT_LABELS: ReadonlyArray<{ text: string; position: readonly [number, number, number] }> = [
  { text: 'COAL', position: [-15.2, 6.6, 0] },
  { text: 'COAL MILL', position: [-10, 4.55, 0] },
  { text: 'BOILER', position: [-3.5, 17.35, 0] },
  { text: 'TURBINE', position: [6.2, 5.15, 0] },
  { text: 'CONDENSER', position: [4.8, 3.7, 3.9] },
  { text: 'FEEDWATER PUMP', position: [0.25, 3.25, 8.2] },
  { text: 'GENERATOR', position: [12.8, 5.1, 0] },
  { text: 'COOLING SYSTEM', position: [11.2, 15.7, -9.5] },
]
