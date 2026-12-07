import type { EquipmentId } from '../components/plant/equipment'

/* Which raw tags of GET /runtime/raw feed which equipment. The tag names are the ones the route serves (the 600 MW
   replay row); the route's own names carry line breaks, which are collapsed here. A name that is not in the latest row
   gives no value, never a zero. The generator's power comes from GET /runtime/latest instead. */

export type Spec = { label: string; unit: string; names?: readonly string[]; combine?: 'mean' | 'sum'; pattern?: RegExp }
export type FeatureIndex = Map<string, { name: string; value: number }>

const clean = (name: string): string => name.normalize('NFKC').replace(/\s+/g, ' ').trim()
const keyOf = (name: string): string => clean(name).toLowerCase()

export function indexFeatures(features: Record<string, number> | undefined): FeatureIndex {
  const index: FeatureIndex = new Map()
  for (const [name, value] of Object.entries(features ?? {})) {
    if (typeof value === 'number' && Number.isFinite(value)) index.set(keyOf(name), { name: clean(name), value })
  }
  return index
}

export function read(index: FeatureIndex, spec: Spec): { value: number | null; used: string[] } {
  const found = spec.pattern
    ? [...index.entries()].filter(([key]) => spec.pattern!.test(key)).map(([, hit]) => hit)
    : (spec.names ?? []).map((name) => index.get(keyOf(name))).filter((hit): hit is { name: string; value: number } => hit !== undefined)
  if (found.length === 0) return { value: null, used: [] }
  const used = found.map((hit) => hit.name)
  if (spec.combine === 'sum' || spec.pattern) return { value: found.reduce((sum, hit) => sum + hit.value, 0), used }
  if (spec.combine === 'mean') return { value: found.reduce((sum, hit) => sum + hit.value, 0) / found.length, used }
  return { value: found[0].value, used: [found[0].name] }
}

const RAW = {
  steamPressure: 'Fresh steam pressure\n(MPa)',
  steamTemperature: ['A-side SH steam temperature\n(℃)', 'B-side SH steam temperature\n(℃)'],
  oxygen: ['A-side flue gas oxygen content\n（%）', 'B-side flue gas oxygen content\n（%）'],
  feedwaterFlow: 'Feed water flow rate\n（t/h）',
  feedwaterPressure: 'Feedwater pressure\n(MPa)',
  drumPressure: 'Drum pressure\n(MPa)',
  reheatFlow: 'Reheat steam flow rate\n(t/h)',
  reheatTemperature: ['A-side reheater outlet steam temperature\n(℃)', 'B-side reheater outlet steam temperature\n(℃)'],
  superheatedPressure: ['A-side superheated steam pressure\n(MPa)', 'B-side superheated steam pressure\n(MPa)'],
  flueGasTemperature: ['A-side air preheater outlet flue gas temperature\n(℃)', 'B-side air preheater outlet flue gas temperature\n(℃)'],
} as const

export const SPEC = {
  steamPressure: { label: 'Steam pressure', unit: 'MPa', names: [RAW.steamPressure] },
  steamTemperature: { label: 'Steam temperature', unit: '°C', names: RAW.steamTemperature, combine: 'mean' },
  oxygen: { label: 'Flue gas O₂', unit: '%', names: RAW.oxygen, combine: 'mean' },
  feedwaterFlow: { label: 'Feedwater flow', unit: 't/h', names: [RAW.feedwaterFlow] },
  coalFlow: { label: 'Coal flow', unit: 't/h', pattern: /#\d+ coal mill .*output/ },
  drumPressure: { label: 'Drum pressure', unit: 'MPa', names: [RAW.drumPressure] },
  feedwaterPressure: { label: 'Feedwater pressure', unit: 'MPa', names: [RAW.feedwaterPressure] },
  flueGasTemperature: { label: 'Flue gas temperature', unit: '°C', names: RAW.flueGasTemperature, combine: 'mean' },
  reheatFlow: { label: 'Reheat steam flow', unit: 't/h', names: [RAW.reheatFlow] },
  reheatTemperature: { label: 'Reheat temperature', unit: '°C', names: RAW.reheatTemperature, combine: 'mean' },
  turbineSteamPressure: { label: 'Steam pressure', unit: 'MPa', names: RAW.superheatedPressure, combine: 'mean' },
} satisfies Record<string, Spec>

export type Equipment = { title: string; readings: readonly Spec[]; noTag?: string }

const NO_TAG = 'No measured tag for this equipment in the 600 MW data'

export const EQUIPMENT: Record<EquipmentId, Equipment> = {
  CoalHandlingSystem: { title: 'Coal handling', readings: [SPEC.coalFlow] },
  CoalMill: { title: 'Coal mill', readings: [SPEC.coalFlow] },
  BoilerSystem: { title: 'Boiler', readings: [SPEC.steamTemperature, SPEC.steamPressure, SPEC.drumPressure, SPEC.coalFlow, SPEC.feedwaterFlow] },
  Chimney: { title: 'Chimney and stack', readings: [SPEC.oxygen, SPEC.flueGasTemperature] },
  TurbineSystem: { title: 'Turbine', readings: [SPEC.turbineSteamPressure, SPEC.steamTemperature, SPEC.reheatFlow, SPEC.reheatTemperature] },
  Generator: { title: 'Generator', readings: [] },
  StepUpTransformer: { title: 'Step-up transformer', readings: [], noTag: 'The replay has no transformer data: the 600 MW data stops at the generator' },
  CondenserSystem: { title: 'Condenser', readings: [], noTag: NO_TAG },
  FeedwaterSystem: { title: 'Feedwater system', readings: [SPEC.feedwaterFlow, SPEC.feedwaterPressure] },
  FeedwaterPump: { title: 'Feedwater pump', readings: [SPEC.feedwaterFlow, SPEC.feedwaterPressure] },
  CoolingSystem: { title: 'Cooling system', readings: [], noTag: NO_TAG },
  ProcessPipes: { title: 'Process piping', readings: [{ ...SPEC.steamPressure, label: 'Main steam pressure' }, SPEC.feedwaterFlow] },
}

export const EQUIPMENT_ORDER: readonly EquipmentId[] = [
  'CoalHandlingSystem', 'CoalMill', 'BoilerSystem', 'Chimney', 'TurbineSystem', 'Generator', 'StepUpTransformer', 'CondenserSystem',
  'FeedwaterSystem', 'FeedwaterPump', 'CoolingSystem', 'ProcessPipes',
]

/** The five readings of the strip under the drawing. */
export const KPI: readonly Spec[] = [SPEC.steamPressure, SPEC.steamTemperature, SPEC.oxygen, SPEC.feedwaterFlow, SPEC.coalFlow]
