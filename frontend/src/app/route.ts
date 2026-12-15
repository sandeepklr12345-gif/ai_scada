import { useSyncExternalStore } from 'react'

// Navigation, titles and source selection all use the same route IDs.
export const simulationPages = {
  home: 'Home',
  plant: 'Plant',
  grid: 'Grid',
  controls: 'Controls',
  trends: 'Trends',
  'sim-forecast': 'Forecasts',
  health: 'Machine health',
  'sim-alarms': 'Alarms',
  faults: 'Faults',
  'sim-checks': 'AI checks',
  'sim-details': 'Details',
} as const

export const lessonPages = { practice: 'Practice scenarios', demo: 'Demo mode' } as const

export const researchPages = {
  overview: 'Plant overview',
  forecast: 'Load forecast',
  alarms: 'Alarms and decisions',
  'sensor-cards': 'Sensor cards',
  'outage-risk': 'Outage risk',
  lineage: 'Lineage',
  details: 'Details',
} as const

export type SimViewId = keyof typeof simulationPages
export type ReplayViewId = keyof typeof researchPages
export type ViewId = SimViewId | ReplayViewId | keyof typeof lessonPages
export type SourceId = 'simulation' | 'replay' | 'lesson'
export type Route = { view: ViewId; param: string | null }

export const pageTitles = { ...simulationPages, ...researchPages, ...lessonPages, 'sim-alarms': 'Alarms and log', faults: 'Fault injection' }
export const sourceOf = (view: ViewId): SourceId => Object.hasOwn(lessonPages, view) ? 'lesson' : Object.hasOwn(simulationPages, view) ? 'simulation' : 'replay'

export function parseRoute(hash: string): Route {
  const [name, param] = hash.replace(/^#\/?/, '').split('/')
  const view = Object.hasOwn(pageTitles, name) ? name as ViewId : 'home'
  try {
    return { view, param: param ? decodeURIComponent(param) : null }
  } catch {
    // A malformed bookmark must not prevent the shell from rendering.
    return { view, param: null }
  }
}

export const hrefOf = (view: ViewId, param?: string | null): string => `#/${view}${param ? `/${encodeURIComponent(param)}` : ''}`
export const lineageHref = (runId: string | null | undefined): string => (runId ? hrefOf('lineage', runId) : hrefOf('lineage'))

const subscribe = (listener: () => void) => {
  window.addEventListener('hashchange', listener)
  return () => window.removeEventListener('hashchange', listener)
}

let cache: { hash: string; route: Route } | null = null
function snapshot(): Route {
  const hash = window.location.hash
  if (cache?.hash !== hash) cache = { hash, route: parseRoute(hash) }
  return cache.route
}

export const useRoute = (): Route => useSyncExternalStore(subscribe, snapshot)
