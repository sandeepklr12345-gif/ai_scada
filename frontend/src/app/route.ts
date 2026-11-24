import { useSyncExternalStore } from 'react'

/* Hash routes written by hand: #/overview, #/forecast, #/alarms, #/sensor-cards[/unit1|/unit2], #/lab-node,
   #/outage-risk, #/lineage[/<run id>]. An empty or unknown hash is the overview. */

export type ViewId = 'overview' | 'forecast' | 'alarms' | 'sensor-cards' | 'lab-node' | 'outage-risk' | 'lineage'
export type Route = { view: ViewId; param: string | null }

const VIEWS: readonly ViewId[] = ['overview', 'forecast', 'alarms', 'sensor-cards', 'lab-node', 'outage-risk', 'lineage']

export function parseRoute(hash: string): Route {
  const [name, param] = hash.replace(/^#\/?/, '').split('/')
  const view = VIEWS.find((id) => id === name) ?? 'overview'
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
