import { useSyncExternalStore } from 'react'
import { refreshNow, useResource } from '../api/client'
import type { Resource } from '../api/client'

/* The only place that sends a command, and it can reach only the simulated plant (scripts/simulator, 127.0.0.1:8001).
   Reading uses the same GET poller as the replay. Nothing here is shown before the simulator has answered: a command
   has no effect on screen until the next state says so. */

export const simBase = import.meta.env.VITE_SIM_BASE_URL?.replace(/\/$/, '') || 'http://127.0.0.1:8001'
export const POLL_STATE_MS = 1_000
export const POLL_LOG_MS = 2_000
const COMMAND_TIMEOUT_MS = 5_000

export type UnitState = 'RUNNING' | 'STARTING' | 'STOPPING' | 'OFFLINE' | 'TRIPPED'
export type LoopMode = 'AUTO' | 'MANUAL'
export type SimLoop = {
  id: string; title: string; unit: string; mode: LoopMode; setpoint: number; measured: number; output: number; output_name: string
  setpoint_min: number; setpoint_max: number; setpoint_source: 'CURVE' | 'OPERATOR'
}
export type SimAlarm = { id: string; text: string; severity: string; state: 'ACTIVE' | 'CLEARED'; acknowledged: boolean; since_s: number; tag: string; limit: number; value: number }
export type SimMachine = { id: string; title: string; part: string; service_hours: number; starts: number; failed: boolean; maintenance_hours_left: number | null }
export type SimState = {
  run: string; running: boolean; fault: string | null; clock_s: number; wear_hours: number; speed: number; wear_factor: number; paused: boolean
  state: UnitState; stage: string | null
  first_out: { id: string; text: string; clock_s: number; value: number | null; limit: number | null } | null
  breaker_closed: boolean; tags: Record<string, number>; loops: SimLoop[]; valves: Record<string, number>; alarms: SimAlarm[]; faults: string[]; machines: SimMachine[]
}
export type SimStatus = { note: string; running: boolean; fault: string | null; lagging: boolean; state: UnitState; clock_s: number }
export type SimTag = { id: string; unit: string; title: string; setpoint: string | null }
export type SimTags = { tags: SimTag[] }
export type SimLimits = { faults: Record<string, string>; speeds: number[]; wear_factors: number[]; load_ramp_mw_per_min: number; alarms: { tag: string; op: string; limit: number; text: string }[]; trips: { tag: string; op: string; limit: number; text: string }[] }
export type SimSeries = { sample_s: number; rows: ({ clock_s: number } & Record<string, number | null>)[] }
export type SimEvent = { id: number; utc: string; clock_s: number; kind: string; text: string }
export type SimEvents = { events: SimEvent[] }
export type SimCommand = { id: number; utc: string; clock_s: number; operator: string; action: string; args: Record<string, unknown>; result: string; text: string }
export type SimCommands = { commands: SimCommand[]; operator_note: string }

export type SimReason = { tag: string; title: string; unit: string; value: number; usual: number; hours: number }
type Remaining = { low: number; middle: number; high: number; at_cap: boolean }
type Chance = Record<'168' | '720', number>
type Basis = 'AI' | 'HOURS'
type Score = { mae_hours: number; brier_168: number; brier_720: number; range_coverage?: number }
type TestSet = { scores: Record<'ai' | 'hours' | 'average_life', Score> }
export type SimHealthMachine = {
  id: string; title: string; part: string; state: 'IN SERVICE' | 'IN MAINTENANCE' | 'FAILED'; service_hours: number; starts: number; maintenance_hours_left: number | null; repair_hours: number
  verdict: string | null; test: Record<'test' | 'test_out_of_range', TestSet> | null
  estimate: { basis: Basis; remaining: Remaining; chance: Chance; reasons: SimReason[] } | null
}
export type SimAdvice = {
  id: number; machine: string; title: string; level: 'SOON' | 'NOW'; text: string; basis: Basis; raised_s: number; remaining: Remaining; chance: Chance; reasons: SimReason[]
  status: 'OPEN' | 'ACCEPTED' | 'REJECTED' | 'WITHDRAWN' | 'REPLACED' | 'CLOSED'; decided_by: string | null; decided_s: number | null; closed: string | null
}
export type SimHealth = {
  note: string; limits: { reading: string; proposal: string; reasons: string }; missing: string | null; blocked: string | null; read_at_s: number | null; faults_active: boolean
  wear_factor: number; speed: number; machines: SimHealthMachine[]; advice: SimAdvice[]
}

export const useSim = <T,>(path: string | null, intervalMs: number = POLL_STATE_MS): Resource<T> => useResource<T>(path && `${simBase}/sim/${path}`, intervalMs)
export const useSimState = (): Resource<SimState> => useSim<SimState>('state')

/* ---- commands ---- */

const KEY = 'ai-scada-sim-operator'
/** The same rule as the simulator's, so a name it would refuse is caught while typing. */
export const operatorOk = (name: string): boolean => /^[\p{L}\p{N}_ .'-]{1,40}$/u.test(name.trim()) && name.trim().length > 0

export type Outcome = { ok: boolean; text: string; at: Date }
export type CommandDesk = { operator: string; busy: boolean; last: Outcome | null }

function savedOperator(): string {
  try {
    return window.localStorage.getItem(KEY) ?? ''
  } catch {
    return ''
  }
}

let desk: CommandDesk = { operator: savedOperator(), busy: false, last: null }
const listeners = new Set<() => void>()
function update(change: Partial<CommandDesk>): void {
  desk = { ...desk, ...change }
  listeners.forEach((listener) => listener())
}
const subscribe = (listener: () => void) => {
  listeners.add(listener)
  return () => {
    listeners.delete(listener)
  }
}
export const useCommandDesk = (): CommandDesk => useSyncExternalStore(subscribe, () => desk)

export function setOperator(operator: string): void {
  update({ operator })
  try {
    window.localStorage.setItem(KEY, operator)
  } catch {
    /* the name is then typed again next time */
  }
}

function explain(status: number, body: unknown): string {
  const { text, detail } = (body ?? {}) as { text?: unknown; detail?: unknown }
  if (typeof text === 'string' && text) return text
  return typeof detail === 'string' ? detail : `the simulator answered HTTP ${status}`
}

/** Sends one command. True only when the simulator said it accepted it. */
export async function sendCommand(action: string, args: Record<string, string | number | boolean> = {}): Promise<boolean> {
  if (desk.busy || !operatorOk(desk.operator)) return false
  update({ busy: true })
  let outcome: Outcome
  try {
    const response = await fetch(`${simBase}/sim/commands`, {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ operator: desk.operator.trim(), action, args }),
      signal: AbortSignal.timeout(COMMAND_TIMEOUT_MS),
    })
    const body: unknown = await response.json().catch(() => null)
    outcome = { ok: response.ok, text: explain(response.status, body), at: new Date() }
  } catch {
    outcome = { ok: false, text: 'No answer from the simulator. The command may or may not have been carried out: check the command log.', at: new Date() }
  }
  update({ busy: false, last: outcome })
  refreshNow(`${simBase}/sim/`)
  return outcome.ok
}

/* ---- text ---- */

/** Seconds of the simulation clock as '2 d 03:04:05'. It has no date: it starts at 0 each time the simulator starts. */
export function simClock(seconds: number | null | undefined): string | null {
  if (seconds === null || seconds === undefined || !Number.isFinite(seconds)) return null
  const s = Math.max(0, Math.floor(seconds))
  const two = (n: number) => String(n).padStart(2, '0')
  const clock = `${two(Math.floor((s % 86_400) / 3600))}:${two(Math.floor((s % 3600) / 60))}:${two(s % 60)}`
  return s >= 86_400 ? `${Math.floor(s / 86_400)} d ${clock}` : clock
}

const DIGITS: Record<string, number> = { MPa: 2, '%': 2, kPa: 2, 'mm/s': 2, rpm: 0, 't/h': 0 }
export const digitsOf = (unit: string): number => DIGITS[unit] ?? 1
export const simValue = (value: number | null | undefined, unit: string): string | null =>
  value === null || value === undefined || !Number.isFinite(value) ? null : value.toFixed(digitsOf(unit))
export const hoursText = (hours: number): string => `${Math.round(hours).toLocaleString('en-GB')} h`
export const daysText = (hours: number): string => (hours < 48 ? `${Math.round(hours)} h` : `${Math.round(hours / 24)} d`)
export const chanceText = (chance: number): string => (chance < 0.01 ? '< 1 %' : chance > 0.99 ? '> 99 %' : `${Math.round(chance * 100)} %`)
export const BASIS_TEXT = { AI: 'AI', HOURS: 'Hours baseline' } as const
