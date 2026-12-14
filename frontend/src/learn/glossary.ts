import type { EquipmentId } from '../components/plant/equipment'
import { EQUIPMENT, EQUIPMENT_ORDER } from '../views/plantData'

const roles: Record<EquipmentId, string> = {
  CoalHandlingSystem: 'Moves fuel from storage towards the mill.',
  CoalMill: 'Grinds the fuel before it reaches the boiler.',
  BoilerSystem: 'Heats water to make high-pressure steam.',
  Chimney: 'Carries exhaust gases away from the boiler.',
  TurbineSystem: 'Steam turns the turbine blades and spins the generator shaft.',
  Generator: 'Converts the rotation of the turbine shaft into electrical power.',
  StepUpTransformer: 'Raises voltage so electricity can travel long distances with less loss.',
  CondenserSystem: 'Cools used steam back into water.',
  FeedwaterSystem: 'Returns water to the boiler for the next cycle.',
  FeedwaterPump: 'Pushes water into the high-pressure boiler.',
  CoolingSystem: 'Removes heat from the water used to cool the condenser.',
  ProcessPipes: 'Carry water and steam between machines.',
}

export const READINGS: Record<EquipmentId, { tags: readonly string[]; machine?: string }> = {
  CoalHandlingSystem: { tags: ['coal_flow'] },
  CoalMill: { tags: ['mill_vibration', 'mill_current', 'coal_flow'], machine: 'mill' },
  BoilerSystem: { tags: ['steam_pressure', 'steam_temperature', 'steam_flow', 'drum_level', 'spray_flow', 'feedwater_mismatch'], machine: 'boiler' },
  Chimney: { tags: ['oxygen'] },
  TurbineSystem: { tags: ['turbine_speed', 'turbine_vibration', 'turbine_bearing_temperature'], machine: 'turbine' },
  Generator: { tags: ['power', 'load_target', 'generator_winding_temperature'], machine: 'generator' },
  StepUpTransformer: { tags: ['gt_top_oil_c', 'gt_oil_level_pct', 'gt_tray_wet', 'gt_access_area_oil_kg', 'gt_oil_shortfall_pct', 'gt_loss_residual_mw', 'gt_loss_margin_mw', 'gt_export_age_s', 'gt_winding_c', 'gt_load_pct', 'gt_air_c', 'gt_input_mw', 'gt_export_mw', 'aux_mw', 'gt_coolers_running', 'gt_coolers_mismatch', 'gt_ageing_rate'] },
  CondenserSystem: { tags: ['condenser_pressure', 'cw_in', 'cw_out'], machine: 'condenser' },
  FeedwaterSystem: { tags: ['feedwater_flow', 'drum_level', 'feedwater_mismatch'] },
  FeedwaterPump: { tags: ['pump_vibration', 'pump_current', 'feedwater_flow'], machine: 'pump' },
  CoolingSystem: { tags: ['cw_in', 'cw_out'] },
  ProcessPipes: { tags: ['steam_pressure', 'steam_flow', 'spray_flow'] },
}
const examples: Record<EquipmentId, [string[], string]> = {
  CoalHandlingSystem: [['fuel handling'], 'A conveyor supplies the mill before coal reaches the boiler.'],
  CoalMill: [['mill', 'pulveriser'], 'Fine particles burn more evenly than large lumps.'],
  BoilerSystem: [['steam generator'], 'Steam pressure helps describe how hard the steam can push.'],
  Chimney: [['chimney', 'stack'], 'Oxygen in the exhaust helps describe combustion.'],
  TurbineSystem: [['steam turbine'], 'Steam does work as it expands through the blades.'],
  Generator: [['alternator'], 'Some of the electricity it makes powers the plant itself.'],
  StepUpTransformer: [['transformer', 'gsu'], 'For the same power, higher voltage allows lower current in the line.'],
  CondenserSystem: [['condenser unit'], 'Steam condenses on the outside of cool tubes.'],
  FeedwaterSystem: [['feedwater'], 'The loop reuses water from the condenser.'],
  FeedwaterPump: [['pump'], 'The pump raises water pressure before the boiler.'],
  CoolingSystem: [['cooling'], 'Cooling water carries heat away from the condenser.'],
  ProcessPipes: [['pipes', 'piping'], 'Steam pipes carry energy from boiler to turbine.'],
}

export type Term = { title: string; definition: string; example: string; aliases: string[]; equipment?: EquipmentId }
const machines: Term[] = EQUIPMENT_ORDER.map(equipment => ({
  title: EQUIPMENT[equipment].title, definition: roles[equipment], aliases: examples[equipment][0],
  example: examples[equipment][1], equipment,
}))

export const glossary: Term[] = [...machines,
  { title: 'Net export', aliases: ['export', 'export meter', 'power leaving the plant'], equipment: 'StepUpTransformer',
    definition: 'Power measured as it leaves the plant for the grid.', example: 'If the meter stops updating, export is unknown even if the generator is running.' },
  { title: 'Local demand', aliases: ['demand', 'load requested'],
    definition: 'Power requested by all three local customer groups.', example: 'Other grid sources can help meet demand.' },
  { title: 'Grid losses', aliases: ['network losses', 'line losses'],
    definition: 'Power lost in lines, the substation and feeders in the grid model.', example: 'Wires warm as current flows through them.' },
  { title: 'Plant state', aliases: ['unit state', 'status'],
    definition: 'The current stage of operation, from startup through shutdown or a trip.', example: 'A trip means protection has stopped the unit.' },
  { title: 'Stale meter', aliases: ['stale', 'meter age'], equipment: 'StepUpTransformer',
    definition: 'The last export sample is older than the current simulation tick.', example: 'An old reading cannot verify current output or meter-based losses.' },
  { title: 'Megawatt', aliases: ['MW', 'megawatts'], equipment: 'Generator',
    definition: 'A unit of power equal to one million watts.', example: 'One megawatt for one hour supplies one megawatt-hour of energy.' },
  { title: 'Setpoint', aliases: ['target', 'set point'],
    definition: 'The value an automatic controller aims to maintain.', example: 'The generator output can lag behind its load target.' },
  { title: 'Persistence', aliases: ['baseline', 'forecast'],
    definition: 'A benchmark that carries the latest observation forward.', example: 'If the latest power is 400 MW, persistence predicts 400 MW at each horizon.' },
  { title: 'Mean absolute error', aliases: ['MAE'],
    definition: 'The average size of forecast misses, ignoring their direction.', example: 'Errors of minus 2 and plus 4 MW average 3 MW in magnitude.' },
  { title: 'Trip', aliases: ['first out', 'shutdown'],
    definition: 'An automatic or emergency stop of the unit.', example: 'The first-out record identifies the first protection that acted.' },
]

export const termFor = (id: EquipmentId) => machines.find(term => term.equipment === id)!
export const normalise = (text: string) => text.normalize('NFKC').toLowerCase().replace(/[^a-z0-9]+/g, ' ').trim()
export function searchTerms(query: string) {
  const search = normalise(query)
  return glossary.filter(term => [term.title, ...term.aliases, term.definition].some(word => normalise(word).includes(search)))
}
