import { useSyncExternalStore } from 'react'

/* Hash routes written by hand. A view belongs to one source, so the source is never a separate setting that could
   disagree with the page: the simulated plant (#/home, #/plant, #/controls, #/trends, #/sim-forecast, #/health, #/sim-alarms, #/faults, #/sim-checks) or the historical replay
   (#/overview, #/forecast, #/alarms, #/sensor-cards[/unit1|/unit2],
   #/outage-risk, #/lineage[/<run id>], #/details). An empty or unknown hash is the home page (#/home),
   which has its own page frame. */

export type SimViewId = 'home' | 'plant' | 'grid' | 'controls' | 'trends' | 'sim-forecast' | 'health' | 'sim-alarms' | 'faults' | 'sim-checks' | 'sim-details'
export type ReplayViewId = 'overview' | 'forecast' | 'alarms' | 'sensor-cards' | 'outage-risk' | 'lineage' | 'details'
export type ViewId = SimViewId | ReplayViewId
export type SourceId = 'simulation' | 'replay'
export type Route = { view: ViewId; param: string | null }

const SIM_VIEWS: readonly ViewId[] = ['home', 'plant', 'grid', 'controls', 'trends', 'sim-forecast', 'health', 'sim-alarms', 'faults', 'sim-checks', 'sim-details']
const VIEWS: readonly ViewId[] = [...SIM_VIEWS, 'overview', 'forecast', 'alarms', 'sensor-cards', 'outage-risk', 'lineage', 'details']
export const sourceOf = (view: ViewId): SourceId => (SIM_VIEWS.includes(view) ? 'simulation' : 'replay')

export function parseRoute(hash: string): Route {
  const [name, param] = hash.replace(/^#\/?/, '').split('/')
  const view = VIEWS.find((id) => id === name) ?? 'home'
  return { view, param: param ? decodeURIComponent(param) : null }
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
