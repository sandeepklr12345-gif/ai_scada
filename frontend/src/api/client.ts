import { useCallback, useSyncExternalStore } from 'react'

/* The only way the screens talk to the API. GET only: there is no function here that sends anything else, and the
   backend refuses every other method (docs/API_CONTRACT.md).

   One poller per path, shared by every component that asks for it, started by the first subscriber and stopped by the
   last. It does not poll while the tab is hidden and fetches at once when the tab comes back. A failed request turns
   the resource into an error: the old value is dropped, never shown as if it were current. */

export const POLL_REPLAY_MS = 10_000 // stored replay data does not change faster than this matters
export const POLL_SLOW_MS = 60_000 // lineage, outage risk, sensor cards, model list, banner
const REQUEST_TIMEOUT_MS = 8_000

const apiBase = import.meta.env.VITE_API_BASE_URL?.replace(/\/$/, '') || 'http://127.0.0.1:8000'

export type Resource<T> =
  | { status: 'idle' }
  | { status: 'loading' }
  | { status: 'ok'; data: T; at: Date }
  | { status: 'error'; message: string; at: Date }

const IDLE: Resource<never> = { status: 'idle' }
const LOADING: Resource<never> = { status: 'loading' }

export async function getJson<T>(path: string, signal: AbortSignal): Promise<T> {
  const response = await fetch(`${apiBase}${path}`, { method: 'GET', signal, headers: { Accept: 'application/json' } })
  if (!response.ok) throw new Error(`HTTP ${response.status}`)
  return (await response.json()) as T
}

type Entry = { value: Resource<unknown>; listeners: Set<() => void>; timer: number; controller: AbortController | null }
const entries = new Map<string, Entry>()

async function refresh(path: string, entry: Entry): Promise<void> {
  entry.controller?.abort()
  const controller = new AbortController()
  entry.controller = controller
  let timedOut = false
  const timer = window.setTimeout(() => {
    timedOut = true
    controller.abort()
  }, REQUEST_TIMEOUT_MS)
  let next: Resource<unknown>
  try {
    next = { status: 'ok', data: await getJson<unknown>(path, controller.signal), at: new Date() }
  } catch (error) {
    if (entry.controller !== controller) return // superseded by a newer request, or nobody is listening any more
    const message = timedOut ? 'no answer within 8 s' : error instanceof Error ? error.message : 'request failed'
    next = { status: 'error', message, at: new Date() }
  } finally {
    window.clearTimeout(timer)
  }
  if (entry.controller !== controller) return
  entry.value = next
  entry.listeners.forEach((listener) => listener())
}

function subscribe(path: string, intervalMs: number, listener: () => void): () => void {
  let entry = entries.get(path)
  if (!entry) {
    const created: Entry = { value: LOADING, listeners: new Set(), timer: 0, controller: null }
    // the first subscriber sets the interval for this path
    created.timer = window.setInterval(() => {
      if (!document.hidden) void refresh(path, created)
    }, intervalMs)
    entries.set(path, created)
    void refresh(path, created)
    entry = created
  }
  const current = entry
  current.listeners.add(listener)
  return () => {
    current.listeners.delete(listener)
    if (current.listeners.size === 0) {
      window.clearInterval(current.timer)
      current.controller?.abort()
      current.controller = null
      if (entries.get(path) === current) entries.delete(path)
    }
  }
}

document.addEventListener('visibilitychange', () => {
  if (!document.hidden) entries.forEach((entry, path) => void refresh(path, entry))
})

/** The latest reply of a GET route, refreshed every `intervalMs` while the tab is visible. A null path asks for nothing. */
export function useResource<T>(path: string | null, intervalMs: number = POLL_REPLAY_MS): Resource<T> {
  const subscribeTo = useCallback((listener: () => void) => (path ? subscribe(path, intervalMs, listener) : () => {}), [path, intervalMs])
  const snapshot = useCallback((): Resource<unknown> => (path ? (entries.get(path)?.value ?? LOADING) : IDLE), [path])
  return useSyncExternalStore(subscribeTo, snapshot) as Resource<T>
}

export const dataOf = <T,>(resource: Resource<T>): T | null => (resource.status === 'ok' ? resource.data : null)
