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
export type SimIncident = { subsystem: string; fault: string; occurrence: number }
export type SimAlarm = { occurrence?: number; incident?: SimIncident | null; id: string; text: string; severity: string; state: 'ACTIVE' | 'CLEARED'; acknowledged: boolean; since_s: number; tag: string; limit: number; value: number }
export type SimMachine = { id: string; title: string; part: string; service_hours: number; starts: number; failed: boolean; maintenance_hours_left: number | null }
export type GridState = {
  export_mw: number
  other_grid_mw: number
  sent_mw: number
  receiving_kv: number | null
  circuits: boolean[]
  loading_pct: number
  amps: number
  trip_in_s: number | null
  tripped: boolean
  station_available: boolean
  line_loss_mw: number
  station_loss_mw: number
  feeder_loss_mw: number
  delivered_mw: number
  unserved_mw: number
  unserved_mwh: number
  zones: {
    name: string
    connected: boolean
    end_kv: number | null
    feeders: number
    demand_mw: number
    delivered_mw: number
    loss_mw: number
    amps: number
  }[]
}
export type SimState = {
  data_mode?: string
  grid?: GridState
  run: string; running: boolean; fault: string | null; clock_s: number; wear_hours: number; speed: number; wear_factor: number; paused: boolean
  state: UnitState; stage: string | null
  first_out: { occurrence?: number; id: string; text: string; clock_s: number; value: number | null; limit: number | null } | null
  breaker_closed: boolean; tags: Record<string, number>; loops: SimLoop[]; valves: Record<string, number>; alarms: SimAlarm[]; faults: string[]; machines: SimMachine[]
  /** Absent from a simulator older than the transformer. */
  transformer?: { energised: boolean; groups: SimCoolerGroup[] }
}
export type SimCoolerGroup = { group: number; commanded: boolean; running: boolean; standby: boolean }
export type SimStatus = { note: string; running: boolean; fault: string | null; lagging: boolean; state: UnitState; clock_s: number }
export type SimTag = { id: string; unit: string; title: string; setpoint: string | null; group?: 'plant' | 'transformer' }
export type SimTags = { tags: SimTag[] }
export type SimLimits = { faults: Record<string, string>; speeds: number[]; wear_factors: number[]; load_ramp_mw_per_min: number; alarms: { tag: string; op: string; limit: number; text: string }[]; trips: { tag: string; op: string; limit: number; text: string }[] }
export type SimSeries = { run?: string; sample_s: number; rows: ({ clock_s: number } & Record<string, number | null>)[] }
export type SimEvent = { id: number; utc: string; clock_s: number; kind: string; text: string }
export type SimEvents = { run?: string; events: SimEvent[] }
export type SimCommand = { id: number; utc: string; clock_s: number; operator: string; action: string; args: Record<string, unknown>; result: string; text: string }
export type SimCommands = { run?: string; commands: SimCommand[]; operator_note: string }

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
  run?: string; data_mode?: string; clock_s?: number; state?: UnitState
  note: string; limits: { reading: string; proposal: string; reasons: string }; missing: string | null; blocked: string | null; read_at_s: number | null; faults_active: boolean
  wear_factor: number; speed: number; machines: SimHealthMachine[]; advice: SimAdvice[]
}

export type SimForecastPoint = { minutes: number; verdict: string | null; source: 'AI' | 'PERSISTENCE'; point: number; low: number; high: number }
export type SimForecastLive = { minutes: number; n: number; mae_ai: number | null; mae_persistence: number | null; inside_ai: number | null }
type ForecastScore = { mae: number; inside: number; n: number }
export type SimForecastTag = {
  id: string; title: string; unit: string; now: number | null; forecasts: SimForecastPoint[]; live: SimForecastLive[]
  verdicts: Record<string, string | null>; test: Record<string, { ai: ForecastScore; persistence: ForecastScore } | null>
}
export type SimForecastWarning = { id: string; tag: string; minutes: number; limit: number; point: number; low: number; high: number; severity: string; text: string }
export type SimForecast = {
  run?: string; data_mode?: string
  clock_s: number; state: UnitState; layer: 1; status: string; note: string; horizons_minutes: number[]; origin_clock_s: number | null
  step_minutes: number; model: string
  tags: SimForecastTag[]; warnings: SimForecastWarning[]; limits: Record<'reading' | 'interval' | 'source' | 'live', string>
}
export type SimLayer = { layer: number; name: string; reads: string | null; status: string; detail: string; page?: string }
export type SimLayers = { clock_s: number; layers: SimLayer[] }

type Errors = { mae: number; rmse: number; bias: number }
export type CheckComparison = 'LOWER_ERROR_THAN_BASELINE' | 'NOT_LOWER_ERROR_THAN_BASELINE' | 'TOO_FEW'
export type ForecastCheck = { tag: string; minutes: number; n: number; ai: Errors | null; persistence: Errors | null; inside_ai: number | null; rmse_skill: number | null; comparison: CheckComparison }
type RemainingCheck = { n: number; mae_hours: number; inside: number } | null
export type ChanceCheck = { n: number; failed_within: number; brier_ai: number | null; brier_hours: number | null; mean_ai: number | null; brier_skill: number | null; comparison: CheckComparison }
export type MachineCheck = {
  machine: string; estimates: number; lives_failed: number; lives_maintained: number
  remaining: { ai: RemainingCheck; hours: RemainingCheck; n_rows: number; comparison: CheckComparison }; chance: Record<'168' | '720', ChanceCheck>
}
export type AdviceOutcomes = { CONFIRMED: number; NOT_CONFIRMED: number; CUT_BY_MAINTENANCE: number; PENDING: number; confirmed_share: number | null }
export type SimValidation = {
  clock_s: number; note: string; min_pairs: number; outage_hours: number[]; windows_hours: Record<'NOW' | 'SOON', number>
  forecasts: ForecastCheck[]; machines: MachineCheck[]
  advice: { levels: Record<'NOW' | 'SOON', AdviceOutcomes>; failures: number; failures_with_proposal: number }
  warnings: { warnings: number; crossed: number; not_crossed: number; cut: number; crossed_share: number | null; crossings: number; crossings_warned: number; warned_share: number | null; waiting: number }
  /** Absent from a simulator older than the transformer. */
  cooling?: CoolingChecks
}

/* ---- the step-up transformer's cooling monitor (GET /sim/transformer, scripts/simulator/transformer_live.py) ---- */

export type CoolingStatus = 'LEARNING' | 'NORMAL' | 'COOLING_WARNING' | 'SENSOR_SUSPECT' | 'INSUFFICIENT_EVIDENCE'
export type CoolingDetector = 'D0' | 'D0_lowered' | 'D1' | 'D2' | 'sensor'
export type CoolingView = {
  t: number; status: CoolingStatus; model: string | null; reason: string | null
  measured_top_oil_c: number | null; measured_winding_c: number | null; expected_top_oil_c: number | null; band_c: [number, number] | null
  measured_gradient_k: number | null; expected_gradient_k: number | null; loading_pct: number | null; air_c: number | null
  commanded: number; running: number; detectors: Record<CoolingDetector, number | null>; since_t: number | null
  residual_z: number | null; gradient_z: number | null; check: string | null
}
export type CoolingEvidence = {
  measured_top_oil_c?: number | null; expected_top_oil_c?: number | null; band_c: [number, number] | null; measured_winding_c?: number | null
  measured_gradient_k?: number | null; expected_gradient_k?: number | null; loading_pct?: number | null; air_c?: number | null
  commanded?: number; running?: number; since_t?: number | null; detectors: Partial<Record<CoolingDetector, number>>
}
export type SimCoolingAdvice = {
  id: number; kind: 'cooling' | 'signal' | 'sensor'; status_shown: CoolingStatus; component: string; text: string; raised_s: number; evidence: CoolingEvidence
  status: 'OPEN' | 'ACCEPTED' | 'REJECTED' | 'WITHDRAWN' | 'CLOSED'; decided_by: string | null; decided_s: number | null; closed: string | null
}
export type CoolingRule = { id: number; value: number; limit?: number; runs?: number; interval95?: [number, number]; passed: boolean }
export type CoolingStudy = {
  claim: string; note: string; report: string; pass_rules: CoolingRule[]
  false_alarms: Record<'D0' | 'D0_lowered' | 'D2' | 'sensor', { count: number; healthy_days: number; per_day: number; upper95_per_day: number }>
}
type TransformerInterruption = { cause: string; start_s: number; end_s: number | null; pre_trip_mw: number; duration_s: number; estimated_mwh: number }
export type SimTransformer = {
  thermal_outlook?: {
    status: 'unavailable' | 'collecting' | 'normal' | 'accelerated'
    equivalent_hours: number | null
  }
  spill_forecast?: {
    status: 'collecting' | 'steady' | 'rising' | 'reached' | 'missing'
    limit_kg: number
    seconds_to_limit: number | null
    rate_kg_h: number | null
  }
  latest_interruption?: TransformerInterruption | null
  previous_interruptions?: TransformerInterruption[]
  thermal_model_extrapolated?: boolean
  clock_s: number; state: UnitState; note: string; monitor: string; energised: boolean; readings: Record<string, number>; groups: SimCoolerGroup[]
  view: CoolingView | null
  model: { basis: string; rise_k: number; oil_tau_min: number; air_offset_k: number; sigma_k: number; gradient_k: number; gradient_sigma_k: number } | null
  thresholds: { cusum_h: number; sensor_h: number; lowered_top_oil_c: number; lowered_winding_c: number; cusum_k: number; sensor_k: number; band_z: number; source: string; why: string | null }
  study: CoolingStudy | null; advice: SimCoolingAdvice[]
}
export type CoolingChecks = {
  healthy_days: number; false_alarms: Record<CoolingDetector, { count: number; upper95_per_day: number | null }>
  faults: { fault: string; on_s: number; off_s: number | null; delay_s: Record<CoolingDetector, number | null> }[]
  episodes: { clock_s: number; detector: CoolingDetector; kind: 'DETECTION' | 'REPEAT' | 'FALSE' | 'AFTER_FAULT'; fault: string | null; delay_s: number | null }[]
  definitions: Record<'episode' | 'detection' | 'false_alarm', string>
}

export const useSim = <T,>(path: string | null, intervalMs: number = POLL_STATE_MS): Resource<T> => useResource<T>(path && `${simBase}/sim/${path}`, intervalMs)
export const useSimState = (enabled = true): Resource<SimState> => useSim<SimState>(enabled ? 'state' : null)

/* ---- commands ---- */

/* The simulator checks every command against a signed-in operator account and its role (scripts/simulator/access.py).
   The sign-in token is kept for this browser tab only and is sent with each command; the password is never kept. */

const KEY = 'ai-scada-sim-session'

export type Operator = { id: string; name: string; role: string; actions: string[] }
export type Outcome = { ok: boolean; uncertain?: boolean; text: string; at: Date }
export type CommandDesk = { operator: Operator | null; busy: boolean; last: Outcome | null; signIn: { busy: boolean; error: string | null } }
type Saved = Operator & { token: string }

function saved(): Saved | null {
  try {
    const raw = window.sessionStorage.getItem(KEY)
    return raw ? (JSON.parse(raw) as Saved) : null
  } catch {
    return null
  }
}

let token: string | null = saved()?.token ?? null
let desk: CommandDesk = { operator: strip(saved()), busy: false, last: null, signIn: { busy: false, error: null } }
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

function strip(s: Saved | null): Operator | null {
  return s ? { id: s.id, name: s.name, role: s.role, actions: s.actions } : null
}

function keep(next: Saved | null): void {
  token = next?.token ?? null
  try {
    if (next) window.sessionStorage.setItem(KEY, JSON.stringify(next))
    else window.sessionStorage.removeItem(KEY)
  } catch {
    /* then the sign-in lasts until the page is reloaded */
  }
}

/** Why `action` cannot be sent now, or null when it can. The simulator checks the same again. */
export function whyNot(operator: Operator | null, action: string): string | null {
  if (!operator) return 'Sign in first, with your ID and password at the top of the page'
  return operator.actions.includes(action) ? null : `Not allowed for the ${operator.role.toLowerCase()} role`
}

function explain(status: number, body: unknown): string {
  const { text, detail } = (body ?? {}) as { text?: unknown; detail?: unknown }
  if (typeof text === 'string' && text) return text
  return typeof detail === 'string' ? detail : `the simulator answered HTTP ${status}`
}

const post = (path: string, body: unknown, withToken: boolean) =>
  fetch(`${simBase}/sim/${path}`, {
    method: 'POST',
    headers: { 'Content-Type': 'application/json', ...(withToken && token ? { Authorization: `Bearer ${token}` } : {}) },
    body: JSON.stringify(body),
    signal: AbortSignal.timeout(COMMAND_TIMEOUT_MS),
  })

/** The sign-in header for another service on this computer that checks the same operator accounts (the replay API). */
export const authHeader = (): Record<string, string> => (token ? { Authorization: `Bearer ${token}` } : {})

/** Forgets the sign-in after a service said it has ended. */
export function signedOut(why: string | null): void {
  keep(null)
  update({ operator: null, signIn: { busy: false, error: why } })
}

/** A token kept from earlier in this tab ends when the simulator restarts or the shift is over: ask once on load. */
if (token) {
  void fetch(`${simBase}/sim/session`, { headers: { Authorization: `Bearer ${token}` }, signal: AbortSignal.timeout(COMMAND_TIMEOUT_MS) })
    .then((response) => {
      if (response.status === 401) signedOut('Your sign-in has ended. Sign in again.')
    })
    .catch(() => undefined)
}

/** Checks the ID and password with the simulator. True when signed in. */
export async function signIn(operatorId: string, password: string): Promise<boolean> {
  if (desk.signIn.busy) return false
  update({ signIn: { busy: true, error: null } })
  try {
    const response = await post('session', { operator_id: operatorId.trim(), password }, false)
    const body: unknown = await response.json().catch(() => null)
    if (!response.ok) {
      update({ signIn: { busy: false, error: explain(response.status, body) } })
      return false
    }
    const who = body as Saved
    keep({ token: who.token, id: who.id, name: who.name, role: who.role, actions: who.actions })
    update({ operator: strip(who), last: null, signIn: { busy: false, error: null } })
    return true
  } catch {
    update({ signIn: { busy: false, error: 'No answer from the simulator.' } })
    return false
  }
}

export async function signOut(): Promise<void> {
  try {
    await post('session/end', {}, true)
  } catch {
    /* the token is forgotten here anyway, and ends with the shift or a restart of the simulator */
  }
  signedOut(null)
}

/** Sends one command. True only when the simulator said it accepted it. */
export async function sendCommand(action: string, args: Record<string, string | number | boolean> = {}): Promise<boolean> {
  if (desk.busy || whyNot(desk.operator, action) !== null) return false
  update({ busy: true })
  let outcome: Outcome
  try {
    const response = await post('commands', { action, args }, true)
    const body: unknown = await response.json().catch(() => null)
    const accepted = response.ok && (body as { result?: string } | null)?.result === 'ACCEPTED'
    const uncertain = !accepted && (response.ok || response.status >= 500)
    outcome = { ok: accepted, uncertain, text: uncertain ? 'Check the command log before trying again.' : explain(response.status, body), at: new Date() }
    if (response.status === 401) {
      update({ busy: false, last: outcome })
      signedOut(outcome.text)
      return false
    }
  } catch {
    outcome = { ok: false, uncertain: true, text: 'No answer from the simulator. The command may or may not have been carried out: check the command log.', at: new Date() }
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

const DIGITS: Record<string, number> = { MPa: 2, '%': 2, kPa: 2, 'mm/s': 2, rpm: 0, 't/h': 0, count: 0, 'p.u.': 3 }
export const digitsOf = (unit: string): number => DIGITS[unit] ?? 1
export const simValue = (value: number | null | undefined, unit: string): string | null =>
  value === null || value === undefined || !Number.isFinite(value) ? null : value.toFixed(digitsOf(unit)).replace(/^-(0\.?0*)$/, '$1')
export const hoursText = (hours: number): string => `${Math.round(hours).toLocaleString('en-GB')} h`
export const daysText = (hours: number): string => (hours < 48 ? `${Math.round(hours)} h` : `${Math.round(hours / 24)} d`)
export const chanceText = (chance: number): string => (chance < 0.01 ? '< 1 %' : chance > 0.99 ? '> 99 %' : `${Math.round(chance * 100)} %`)
export const BASIS_TEXT = { AI: 'AI', HOURS: 'Hours baseline' } as const
