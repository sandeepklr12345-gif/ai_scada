import type { EquipmentId } from '../components/plant/equipment'
import type { SimState, SimTag } from '../sim/client'
import { plantReadings } from '../home/overviewReadings'
import { equipmentSignals } from '../sim/equipmentSignals'
import { meterIssue } from '../sim/telemetry'
import { EQUIPMENT_ORDER } from '../views/plantData'
import { normalise, READINGS, termFor } from './glossary'

export type Answer = { text: string; link?: string; label?: string; tag?: string; source?: string }
export const fallback = 'I can explain this machine’s purpose, readings or active alarms. Which would you like?'
const unsupported = { text: fallback }
const noData = { text: 'A current simulator reading is unavailable. Check the connection and run status.' }
const questions = [
  ['net export', 'export', 'export meter', 'why is export unavailable', 'why is the meter stale', 'how much power leaves the plant'],
  ['local demand', 'demand', 'how much power is requested'],
  ['grid losses', 'network losses', 'how much power is lost in the grid'],
  ['plant state', 'unit state', 'plant status', 'why did the plant trip'],
]
export function suggestions(id?: EquipmentId) {
  if (!id) return ['Net export', 'Local demand', 'Grid losses', 'Plant state']
  const title = termFor(id).title
  return ['What does the ' + title + ' do?', title + ' readings', title + ' alarms']
}

// Match entire supported questions. Never guess from substrings or run actions.
function match(query: string, selected?: EquipmentId) {
  const hits: { id: EquipmentId; intent: 'role' | 'readings' | 'alarms' }[] = []
  for (const id of EQUIPMENT_ORDER) {
    const term = termFor(id)
    const names = [term.title, ...term.aliases, ...(id === selected ? ['this machine', 'it'] : [])].map(normalise)
    const matches = (pattern: (name: string) => string[]) => names.some(name => pattern(name).includes(query))
    if (matches(n => [n, 'what does the ' + n + ' do', 'what does ' + n + ' do', 'what is a ' + n, 'what is the ' + n, 'explain ' + n])) hits.push({ id, intent: 'role' })
    if (matches(n => [n + ' readings', 'readings for ' + n, 'how is the ' + n + ' running'])) hits.push({ id, intent: 'readings' })
    if (matches(n => [n + ' alarms', n + ' active alarms', 'alarms for ' + n])) hits.push({ id, intent: 'alarms' })
  }
  return hits.length === 1 ? hits[0] : null
}

export function answer(question: string, state: SimState | null, tags: SimTag[], selected?: EquipmentId): Answer {
  const query = normalise(question)
  const readingQueries = [
    ['power', 'generator power', 'generator output', 'how much power is generated'],
    ['steam_pressure', 'boiler pressure', 'steam pressure'],
    ['turbine_speed', 'turbine speed'],
    ['gt_winding_c', 'transformer winding temperature', 'winding temperature'],
    ['gt_top_oil_c', 'transformer oil temperature', 'oil temperature'],
  ]
  const readingTag = readingQueries.find(([, ...names]) => names.some(n => query === n || query === 'what is the ' + n))?.[0]
  const kpi = questions.findIndex(group => group.includes(query) || group.some(q => query === 'what is the ' + q))
  const hit = match(query, selected)
  const loss = ['transformer losses', 'transformer loss', 'power leakage'].includes(query)
  if (hit?.intent === 'role') {
    const term = termFor(hit.id)
    return { text: term.definition + ' ' + term.example, tag: READINGS[hit.id].tags[0], source: 'Equipment guide' }
  }
  if (!hit && kpi === -1 && !loss && !readingTag) return unsupported
  if (!state?.run || state.data_mode !== 'SIMULATED_PLANT' || !state.running || !Number.isFinite(state.clock_s)) return noData
  if (readingTag) {
    const tag = tags.find(t => t.id === readingTag)
    const value = state.tags[readingTag]
    if (!tag || !Number.isFinite(value)) return noData
    const active = state.alarms.filter(a => a.tag === readingTag && a.state === 'ACTIVE')
    const limit = active.map(a => a.text + ' (limit ' + a.limit + ' ' + tag.unit + ').').join(' ')
    return { text: tag.title + ' is ' + value.toFixed(2) + ' ' + tag.unit + '. ' + limit, tag: readingTag }
  }
  if (kpi === 0 || loss) {
    const tag = loss ? 'gt_loss_residual_mw' : 'gt_export_mw'
    const issue = meterIssue(tag, state.tags)
    const age = state.tags.gt_export_age_s
    if (issue) {
      const last = age > 0 && age <= state.clock_s ? ' Last meter sample at ' + (state.clock_s - age).toFixed(1) + ' s of simulation time.' : ''
      return { text: issue + '.' + last + ' Current export and meter-based loss estimates are unavailable. Check the meter age. Missing power does not mean zero.', tag: 'gt_export_age_s' }
    }
    if (loss) {
      const residual = state.tags[tag]
      if (!Number.isFinite(residual)) return noData
      return { text: 'After expected transformer losses, the two meters differ by ' + residual.toFixed(3) +
        ' MW. Meter error can contribute. This difference alone cannot establish leakage. Review the uncertainty margin.', tag }
    }
  }
  if (kpi >= 0) {
    const reading = plantReadings(state)[kpi]
    const value = reading.value
    if (value === null) return { text: reading.reason + '. ' + reading.hint + '.' }
    if (kpi === 3) return { text: 'Plant state is ' + value + '. ' + (state.state === 'TRIPPED'
      ? 'First trip cause recorded as ' + (state.first_out?.text || 'unknown') + '.' : reading.hint + '.'),
      link: '#/sim-alarms', label: 'Review events' }
    return { text: reading.label + ' is ' + Number(value).toFixed(1) + ' MW. ' + reading.hint + '.',
      ...(kpi === 0 ? { tag: 'gt_export_mw' } : { link: '#/grid', label: 'Inspect grid', source: 'Grid model' }) }
  }
  if (!hit) return unsupported
  const title = termFor(hit.id).title
  if (hit.intent === 'alarms') {
    const active = equipmentSignals(state).signals.filter(s => s.id === hit.id && ['Warning', 'Critical', 'Trip'].includes(s.kind))
    const items = active.map(s => s.kind + ' - ' + s.text + (s.acknowledged === undefined ? '' : s.acknowledged ? ' (acknowledged)' : ' (new)'))
    return { text: title + '. ' + (items.join('. ') || 'No active alarm mapped to this machine. Check the full list for unmapped events.'),
      link: '#/sim-alarms', label: 'Review alarms' }
  }
  const ids = hit.id === 'StepUpTransformer' ? ['gt_top_oil_c', 'gt_winding_c', 'gt_coolers_running'] : READINGS[hit.id].tags.slice(0, 3)
  const readings = ids.map(id => {
    const meta = tags.find(t => t.id === id)
    const value = state.tags[id]
    if (!meta || !Number.isFinite(value)) return null
    return { id, text: meta.title + ' ' + (meterIssue(id, state.tags) ?? value.toFixed(2) + ' ' + meta.unit) }
  }).filter(item => item !== null)
  if (!readings.length) return noData
  const signals = equipmentSignals(state).signals.filter(s => s.id === hit.id)
  const details = signals.map(s => s.kind + ' - ' + s.text + '.').join(' ')
  const review = hit.id === 'StepUpTransformer' ? ' Cooling removes heat. Compare the winding and oil temperature trends with cooler status.' : ''
  return { text: title + '. ' + readings.map(r => r.text).join(', ') + '. ' + details + review, tag: readings[0].id }
}
