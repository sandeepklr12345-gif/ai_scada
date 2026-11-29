import { useCallback, useSyncExternalStore } from 'react'

/* How the screens read the API. GET only, apart from the Research passcode below: the one write, an operator's answer
   to a stored decision, is sent from views/DecisionReview.tsx, and the backend refuses every other method
   (docs/API_CONTRACT.md).

   One poller per path, shared by every component that asks for it, started by the first subscriber and stopped by the
   last. It does not poll while the tab is hidden and fetches at once when the tab comes back. A failed request turns
   the resource into an error: the old value is dropped, never shown as if it were current. */

export const POLL_REPLAY_MS = 10_000 // stored replay data does not change faster than this matters
export const POLL_SLOW_MS = 60_000 // lineage, outage risk, sensor cards, model list, banner
const REQUEST_TIMEOUT_MS = 8_000

export const apiBase = import.meta.env.VITE_API_BASE_URL?.replace(/\/$/, '') || 'http://127.0.0.1:8000'

export type Resource<T> =
  | { status: 'idle' }
  | { status: 'loading' }
  | { status: 'ok'; data: T; at: Date }
  | { status: 'error'; message: string; at: Date }

const IDLE: Resource<never> = { status: 'idle' }
const LOADING: Resource<never> = { status: 'loading' }

/* The Research passcode (scripts/api/research_lock.py). The API answers its data routes only with the token that the
   passcode returned. The token is kept for this tab only (sessionStorage) and is dropped at the first refusal. */

const TOKEN_KEY = 'ai-scada-research-token'
export type ResearchLock = { token: string | null; reason: string | null }
type Refusal = { status?: string; detail?: string; token?: string | null }

function storedToken(): string | null {
  try {
    return window.sessionStorage.getItem(TOKEN_KEY)
  } catch {
    return null
  }
}

let lock: ResearchLock = { token: storedToken(), reason: null }
const lockListeners = new Set<() => void>()

function setLock(next: ResearchLock): void {
  lock = next
  try {
    if (next.token) window.sessionStorage.setItem(TOKEN_KEY, next.token)
    else window.sessionStorage.removeItem(TOKEN_KEY)
  } catch {
    /* the unlock then lasts until the page reloads */
  }
  lockListeners.forEach((listener) => listener())
}

const subscribeLock = (listener: () => void) => {
  lockListeners.add(listener)
  return () => lockListeners.delete(listener)
}

/** Whether this tab has unlocked the Research pages; `reason` says why it is locked, when the API said. */
export const useResearchLock = (): ResearchLock => useSyncExternalStore(subscribeLock, () => lock)

/** The header that unlocks the API's data routes, empty while locked. */
export const researchHeader = (): Record<string, string> => (lock.token ? { 'X-Research-Token': lock.token } : {})

/** The API refused a request sent with `token` because Research is locked: forget that token, unless it was replaced. */
export function researchRefused(token: string | null, reason?: string): void {
  if (token === lock.token) setLock({ token: null, reason: reason ?? null })
}

/** Gives the passcode to the API. Returns null when Research is open, or the reason it is not. */
export async function unlockResearch(passcode: string): Promise<string | null> {
  try {
    const response = await fetch(`${apiBase}/research/session`, {
      method: 'POST',
      headers: { 'Content-Type': 'application/json', Accept: 'application/json' },
      body: JSON.stringify({ passcode }),
    })
    const body = (await response.json().catch(() => ({}))) as Refusal
    if (response.ok && body.token) {
      setLock({ token: body.token, reason: null })
      return null
    }
    return body.detail ?? `Not opened (HTTP ${response.status}).`
  } catch {
    return 'The API does not answer.'
  }
}

/** Locks Research again: the API ends the unlock and the page forgets the token. */
export async function lockResearch(): Promise<void> {
  const headers = researchHeader()
  setLock({ token: null, reason: null })
  await fetch(`${apiBase}/research/session/end`, { method: 'POST', headers }).catch(() => undefined)
}

/** A path of the read-only API, or the full address of another service on this computer (the simulated plant). */
export async function getJson<T>(path: string, signal: AbortSignal): Promise<T> {
  const ours = !path.startsWith('http')
  const token = ours ? lock.token : null
  const headers: Record<string, string> = { Accept: 'application/json', ...(ours ? researchHeader() : {}) }
  const response = await fetch(ours ? `${apiBase}${path}` : path, { method: 'GET', signal, headers })
  if (ours && response.status === 401) {
    const body = (await response.json().catch(() => ({}))) as Refusal
    if (body.status === 'locked') researchRefused(token, body.detail)
  }
  if (!response.ok) throw new Error(`HTTP ${response.status}`)
  return (await response.json()) as T
}

type Entry = { timeoutMs: number; value: Resource<unknown>; listeners: Set<() => void>; timer: number; controller: AbortController | null }
const entries = new Map<string, Entry>()

async function refresh(path: string, entry: Entry): Promise<void> {
  entry.controller?.abort()
  const controller = new AbortController()
  entry.controller = controller
  let timedOut = false
  const timer = window.setTimeout(() => {
    timedOut = true
    controller.abort()
  }, entry.timeoutMs)
  let next: Resource<unknown>
  try {
    next = { status: 'ok', data: await getJson<unknown>(path, controller.signal), at: new Date() }
  } catch (error) {
    if (entry.controller !== controller) return // superseded by a newer request, or nobody is listening any more
    const message = timedOut ? `no answer within ${entry.timeoutMs / 1000} s` : error instanceof Error ? error.message : 'request failed'
    next = { status: 'error', message, at: new Date() }
  } finally {
    window.clearTimeout(timer)
  }
  if (entry.controller !== controller) return
  entry.controller = null
  entry.value = next
  entry.listeners.forEach((listener) => listener())
}

function subscribe(path: string, intervalMs: number, listener: () => void): () => void {
  let entry = entries.get(path)
  if (!entry) {
    const timeoutMs = Math.min(REQUEST_TIMEOUT_MS, Math.max(3_000, intervalMs))
    const created: Entry = { timeoutMs, value: LOADING, listeners: new Set(), timer: 0, controller: null }
    // the first subscriber sets the interval for this path
    created.timer = window.setInterval(() => {
      // a request still waiting is left to finish or time out: replacing it every time would hide a service that hangs
      if (!document.hidden && !created.controller) void refresh(path, created)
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

/** Asks again now for every open path that starts with `prefix`. */
export function refreshNow(prefix: string): void {
  entries.forEach((entry, path) => {
    if (path.startsWith(prefix)) void refresh(path, entry)
  })
}

/** The latest reply of a GET route, refreshed every `intervalMs` while the tab is visible. A null path asks for nothing. */
export function useResource<T>(path: string | null, intervalMs: number = POLL_REPLAY_MS): Resource<T> {
  const subscribeTo = useCallback((listener: () => void) => (path ? subscribe(path, intervalMs, listener) : () => {}), [path, intervalMs])
  const snapshot = useCallback((): Resource<unknown> => (path ? (entries.get(path)?.value ?? LOADING) : IDLE), [path])
  return useSyncExternalStore(subscribeTo, snapshot) as Resource<T>
}

export const dataOf = <T,>(resource: Resource<T>): T | null => (resource.status === 'ok' ? resource.data : null)
