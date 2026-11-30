/* Response shapes of the read-only API (scripts/api, docs/API_CONTRACT.md). Only fields the screens read are typed.
   Every reply from a 600 MW, outage or lineage route carries a `contract` block: where the value comes from. */

export type OriginName = 'MEASURED' | 'DERIVED' | 'CONTEXT' | 'STATUS'

export type Contract = {
  mode: string
  value_origin: OriginName
  lane: string
  source_id: string | null
  unit_id: string | null
  run_id: string | null
  time_basis: string | null
  quality: string[]
  lineage: Record<string, unknown>
  control_path: false
  readiness?: 'READY' | 'NOT_READY' | 'UNAVAILABLE'
}

export type Banner = { mode: string; text: string; live_plant_connection: boolean; control_path: boolean; writes_to_plant: boolean }
export type Health = { status: string; service: string }
export type SystemStatus = {
  checked_utc: string
  database: { state: 'ONLINE' | 'NOT_ANSWERING'; detail: string | null; newest_measurement_id: number | null }
  feed: { state: 'UPDATING' | 'IDLE' | 'WATCHING' | 'UNKNOWN'; watched_seconds: number | null; seconds_since_new_row: number | null; window_seconds: number; what_this_is: string }
}

export type ModelCatalog = {
  forecasting?: { model_family?: string; horizons?: string[] }
  decision_support?: { supported_domains?: string[]; levels?: string[] }
}

export type Measurement = {
  measurement_id: number
  timestamp: string
  value: number
  quality_status: string
}
export type RuntimeLatest = { status: string; measurement: Measurement | null; contract: Contract }

export type RawSnapshot = {
  status: string
  available: boolean
  timestamp?: string
  step?: number
  feature_count?: number
  features: Record<string, number>
  contract: Contract
}

export type Horizon = 2 | 10 | 30
export const HORIZONS: readonly Horizon[] = [2, 10, 30]

export type SeriesPoint = {
  measurement_id: number
  timestamp: string
  measured: number
  quality_status: string
  forecast_2min: number | null
  forecast_10min: number | null
  forecast_30min: number | null
  residual_2min: number | null
  residual_10min: number | null
  residual_30min: number | null
}
export type Series = {
  status: string
  tag: string
  unit: string
  points: SeriesPoint[]
  window: { requested_last: number; n_points: number; first_timestamp: string | null; last_timestamp: string | null; earlier_rows_left_out: number }
  contract: Contract
}

export type ErrorScores = { mae: number; rmse: number; bias: number }
export type HorizonScore = {
  horizon_minutes: Horizon
  n_pairs: number
  forecast: ErrorScores | null
  persistence: ErrorScores | null
  rmse_skill: number | null
  comparison: 'LOWER_RMSE_THAN_PERSISTENCE' | 'NOT_LOWER_RMSE_THAN_PERSISTENCE' | 'TOO_FEW_PAIRS'
}
export type ForecastScores = {
  status: string
  tag: string
  unit: string
  min_pairs: number
  scores: HorizonScore[]
  window: Series['window']
  reading: string
  contract: Contract
}

export type Prediction = {
  prediction_id: number
  timestamp: string
  model_name: string
  prediction_type: string
  predicted_value: number
  prediction_horizon_minutes: number
}
export type Predictions = { status: string; predictions: Prediction[]; contract: Contract }

export type DecisionLevelName = 'LEVEL_1' | 'LEVEL_2' | 'LEVEL_3'
export type DecisionEventRow = {
  event_id: number
  timestamp: string
  alarm_code: string
  severity: string
  status: string
  description: string
  model_domain: string
  decision: { level: DecisionLevelName | null; action: string | null; reason: string | null }
}
export type DecisionHistory = { status: string; events: DecisionEventRow[]; contract: Contract }

export type Interval = { point: number; ci95: [number, number] }

type CandidateBase = {
  tier: string
  model: string
  inputs: string[]
  r2: number
  interval_nominal: number
  not_ready_share: number
  S1_accuracy: boolean
  S2_interval: boolean
  passes: boolean
}
export type Unit1Candidate = CandidateBase & {
  rmse: number
  mae: number
  bias: number
  ratio_vs_b1: Record<'test' | 'first_half' | 'second_half', Interval>
  interval_coverage: Record<'test' | 'first_half' | 'second_half', Interval>
  rmse_inside_envelope: number
  rmse_outside_envelope: number
}
export type Unit2Candidate = CandidateBase & {
  rmse_mwh: number
  bias_mwh: number
  ratio_vs_b1: Record<string, Interval>
  interval_coverage: Interval
  rmse_inside_envelope_mwh: number
  rmse_outside_envelope_mwh: number
}
export type Baseline = { tier: string; baseline: 'B0' | 'B1'; input: string | null; rmse?: number; rmse_mwh?: number; r2: number }

export type Unit1Sensor = {
  sensor: string
  title: string
  target: string
  unit: string | null
  n_fit: number
  n_calibration: number
  n_test: number
  readiness: 'READY' | 'NOT_READY'
  n_candidates: number
  passing: string[]
  candidates: Unit1Candidate[]
  baselines: Baseline[]
}
export type Unit1Card = {
  status: string
  contract: Contract
  estimate_available: boolean
  reason: string
  scope: string
  protocol: { file: string | null; sha256: string | null; declared_utc: string | null; note: string }
  design: { rows: number; gap_rows: number }
  sensors: Unit1Sensor[]
  summary: { candidates: number; passes: string[] }
  limits: string[]
}
export type Unit2Card = {
  status: string
  contract: Contract
  readiness: 'READY' | 'NOT_READY'
  estimate_available: boolean
  reason: string
  protocol: { file: string | null; sha256: string | null; declared_utc: string | null; note: string }
  design: { n_fit: number; n_calibration: number; n_test: number; test_label: string }
  candidates: Unit2Candidate[]
  baselines: Baseline[]
  limits: string[]
}

type OutageEnvelope = {
  status: string
  scope: string | null
  run_id: string
  created_utc: string | null
  snapshot_ts: string | null
  data_matches_expected_snapshot: boolean
  licence: string | null
  attribution: string | null
  contract: Contract
}
export type OutageUnit = {
  unit_id: string
  unit_name: string
  fuel: string
  in_forced_now: number
  n_forced_30d: number
  n_forced_90d: number
  p_7d: number
  p_30d: number
  rank_30d: number
}
export type OutageUnits = OutageEnvelope & {
  as_of_utc: string | null
  model: string | null
  note: string | null
  n_units_total: number
  n_units_returned: number
  units: OutageUnit[]
}
export type FuelRow = {
  fuel: string
  status: string
  n_units?: number
  n_units_with_event?: number
  auc?: Record<string, number>
  d_auc_M1_B1_ci?: [number, number] | null
  within_unit_auc_M1_mean?: number | null
  within_unit_auc_B1_mean?: number | null
}
export type OutageRobustness = OutageEnvelope & {
  by_unit_type_pooled: FuelRow[] | null
  primary_rolling_windows: {
    n_rows: number
    n_positive: number
    n_windows: number
    windows_m1_beats_b1: number
    auc: Record<string, number>
    delta_auc_m1_vs_b1_ci95: [number, number] | null
    brier_skill_m1_vs_b1: number | null
    brier_skill_m1_vs_b1_ci95: [number, number] | null
    evidence_of_gain: boolean
    evidence_rule: string | null
  }
}

export type LineageRun = {
  run_id: string
  report_file: string
  area: string
  created_utc: string | null
  scope: string | null
  code_git_head: string | null
  code_git_branch: string | null
  protocol_sha256: string | null
  /** one hash, or one per data file when a run read several */
  data_sha256: string | Record<string, string> | null
  n_claims?: number
}
export type LineageRuns = { status: string; n_runs: number; runs: LineageRun[] }
export type Claim = {
  claim_id: string
  claim: string
  source_in_paper: string
  script: string
  data: string
  run_id: string
  status: string
  evidence: string
  next_action: string
}
export type LineageRunDetail = { status: string; run: LineageRun; claims_register_available: boolean; claims: Claim[]; claims_by_status: Record<string, number> }
export type LineageClaims = { status: string; n_claims: number; n_returned: number; by_status: Record<string, number>; claims: Claim[] }
