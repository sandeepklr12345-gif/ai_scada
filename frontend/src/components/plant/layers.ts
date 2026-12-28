import type { EquipmentId } from './equipment'

const probes: Partial<Record<EquipmentId, string>> = {
  BoilerSystem: 'steam_temperature', TurbineSystem: 'turbine_bearing_temperature',
  Generator: 'generator_winding_temperature', StepUpTransformer: 'gt_top_oil_c',
  CondenserSystem: 'cw_out', CoolingSystem: 'cw_in',
}

export function heat(id: EquipmentId, tags?: Record<string, number>) {
  const key = probes[id]
  const value = key && tags?.[key]
  if (typeof value !== 'number' || !Number.isFinite(value)) return null
  // Piecewise colour scale for widely separated cooling and steam readings.
  const hue = value <= 100 ? 210 - Math.max(0, value) * 1.65 : Math.max(0, 45 - (value - 100) * 0.09)
  return { value, color: 'hsl(' + hue + ', 88%, 54%)' }
}
