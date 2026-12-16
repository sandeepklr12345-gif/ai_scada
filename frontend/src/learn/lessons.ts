import recordings from './recordings.json'

export type Scenario = keyof typeof recordings
export type MeterFrame = typeof recordings.meter.frames[number]
export type Frame = {
  t: number; state: string; power: number; first: string | null; alarms: string[]
  demand?: number; target?: number; delivered?: number; unmet?: number
  winding?: number; oil?: number; coolers?: number; age?: number
  exportMW?: number | null; residual?: number | null; gridLoss?: number
  circuits?: boolean[]; loading?: number; gridTrip?: boolean; breaker?: boolean; speed?: number
}
type Metric = keyof Pick<Frame, 'power' | 'demand' | 'target' | 'delivered' | 'unmet' | 'exportMW' | 'age' |
  'residual' | 'oil' | 'winding' | 'coolers' | 'loading' | 'speed' | 'gridLoss'>
export const metrics: Record<Metric, [string, string]> = {
  demand: ['Local demand', 'MW'], target: ['Generator target', 'MW'], power: ['Generation', 'MW'],
  delivered: ['Delivered', 'MW'], unmet: ['Unmet demand', 'MW'], exportMW: ['Net export', 'MW'],
  oil: ['Top oil', '°C'], winding: ['Winding', '°C'], coolers: ['Cooler groups running', ''],
  age: ['Meter age', 's'], residual: ['Loss residual', 'MW'], loading: ['Circuit loading', '%'],
  speed: ['Turbine speed', 'rpm'], gridLoss: ['Grid losses', 'MW'],
}

type Lesson = {
  name: string; question: string; fields: Metric[]; event: string; watch: string
  choices: [string, string]; correct: number; outcome: string
}

export const lessons: Record<Scenario, Lesson> = {
  demand: {
    name: 'Demand ramp', question: 'Does the generator target follow local demand?',
    fields: ['demand', 'delivered', 'target', 'exportMW', 'unmet'],
    event: 'All three customer groups request more power in ten steps.',
    watch: 'Compare local demand with delivery and the generator target.',
    choices: ['The target rises with demand', 'The target stays fixed'], correct: 1,
    outcome: 'Demand rises from 360 to 468 MW. The target stays at 440 MW. After plant use and grid losses, about 80 MW of demand goes unmet.',
  },
  heat: {
    name: 'Transformer overheating', question: 'Does a hot winding prove that cooling stopped?',
    fields: ['winding', 'oil', 'coolers', 'power'],
    event: 'The exercise increases winding resistance, adding heat under load.',
    watch: 'Watch winding temperature, oil temperature and the number of running cooler groups.',
    choices: ['No, the coolers are still running', 'Yes, all cooling has stopped'], correct: 0,
    outcome: 'The winding reaches 119.6 °C with four cooler groups running. Increased resistance is the recorded input. Temperature alone cannot establish the cause.',
  },
  meter: {
    name: 'Meter failure', question: 'Did the plant stop exporting when the meter went stale?',
    fields: ['exportMW', 'age', 'power', 'residual'],
    event: 'The export meter stops sending fresh samples.',
    watch: 'Compare meter age with generation. Look for a gap in export and the meter-based loss estimate.',
    choices: ['Export fell to zero', 'Export was unknown'], correct: 1,
    outcome: 'Generation continued. A fresh sample restores the estimate, but the missing interval remains unknown. There is no evidence here of a leak.',
  },
  line: {
    name: 'Transmission fault', question: 'Does losing one circuit immediately interrupt delivery?',
    fields: ['loading', 'delivered', 'demand', 'unmet'],
    event: 'Circuit A becomes unavailable. Circuit B initially carries the transfer alone.',
    watch: 'Compare the first change in circuit loading with the later change in delivered power.',
    choices: ['Delivery continues first, then the corridor trips', 'All delivery stops immediately'], correct: 0,
    outcome: 'Circuit B initially carries 127.4% of its rating. After sustained overload the corridor trips and delivery falls to zero. Both paths later return in this run.',
  },
  stop: {
    name: 'Emergency shutdown', question: 'Why can the generator no longer supply the grid?',
    fields: ['delivered', 'speed', 'power', 'unmet'],
    event: 'An operator emergency stop was recorded in this isolated simulation.',
    watch: 'Check the first recorded cause, breaker position and turbine speed.',
    choices: ['The turbine has already stopped spinning', 'The generator breaker opened'], correct: 1,
    outcome: 'The breaker opened while the turbine was still coasting. The trip locks the normal start sequence. Reset here returns only this recording to the beginning.',
  },
}

export const chapters = [
  { at: 0, title: 'Overview', text: 'Explore a simulated 600 MW unit operating below its rated output. Net export measures power leaving the plant. Demand describes what local customers request.' },
  { at: 20, title: 'Flow', text: 'Steam spins the turbine. Its shaft turns the generator. The transformer raises voltage so electricity can travel to the grid at lower current.' },
  { at: 55, title: 'Fault', text: 'The export meter has stopped updating. The generator still produces power. The blank reading means export is unknown.' },
  { at: 85, title: 'AI advice', text: 'Check the sample age first. Withhold export and the meter-based loss estimate until a fresh reading arrives. A missing measurement cannot establish leakage.' },
  { at: 120, title: 'Recovery', text: 'Fresh samples have returned. Export and the loss estimate can be shown again. The gap in history stays open because we cannot reconstruct those missing measurements.' },
]

export function chapterAt(second: number) {
  return chapters.findLast(c => c.at <= second) ?? chapters[0]
}

export function observation(frame: Frame) {
  if (frame.first) return 'First out · ' + frame.first + '. Breaker ' + (frame.breaker ? 'closed.' : 'open. Normal restart locked.')
  if (frame.circuits) return 'Circuit A ' + (frame.circuits[0] ? 'available' : 'out') +
    ' · Circuit B ' + (frame.circuits[1] ? 'available' : 'out') + (frame.gridTrip ? ' · Corridor tripped' : ' · Corridor in service')
  if (frame.age) return 'Last fresh sample at ' + (frame.t - frame.age) + ' s. Export and paired loss readings withheld.'
  return null
}

export function reading(frame: Frame, id: Metric) {
  if ((id === 'exportMW' || id === 'residual') && frame.age !== undefined && frame.age !== 0) return null
  const value = frame[id]
  return typeof value === 'number' && Number.isFinite(value) ? value : null
}

export type { Metric }
export { recordings }
