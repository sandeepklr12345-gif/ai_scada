/* Plain-language text for the data-quality flags in `contract.quality`. An unknown flag is shown in words made from its
   own name: a flag is never hidden because this table does not know it. */

const FIXED: Record<string, string> = {
  REPLAYED_NOT_LIVE: 'Replayed from stored files, not live',
  REPLAY_CLOCK_NOT_PLANT_CLOCK: 'Replay clock, not a plant clock',
  NO_DATA: 'No data stored yet',
  NO_STORED_PREDICTIONS: 'No stored forecasts',
  DECISION_EVENT_NOT_STORED: 'Advisory generated but review record unavailable',
  NO_STORED_EVENTS: 'No stored decision events',
  SOME_EVENTS_NOT_PARSED: 'Some events could not be read; their stored text is shown',
  TRAINED_AND_EVALUATED_ON_ONE_WEEK: 'Trained and evaluated on one week of data',
  WINDOW_CUT_AT_REPLAY_RESTART: 'Window cut where the replay restarted',
  FORECAST_UNPAIRED_FOR_SOME_POINTS: 'Some points have no stored forecast for them',
  ONE_WEEK_OF_DATA: 'One week of data',
  EXPLORATORY_NO_MULTIPLICITY_CORRECTION: 'Exploratory: many candidates tried, no correction for that',
  NO_YEAR_OR_TIME_ZONE_IN_SOURCE: 'Source has no year or time zone',
  NO_CLOCK_IN_SOURCE_FILES: 'Source files carry no clock',
  SOME_TEST_ROWS_OUTSIDE_INPUT_ENVELOPE: 'Some test rows lie outside the input range seen in fitting',
  PASS_IS_A_CONSISTENCY_CHECK_NOT_INDEPENDENT_EVIDENCE: 'A pass is a consistency check, not independent evidence',
  NO_CANDIDATE_PASSES: 'No candidate passes both declared criteria',
  INTERVAL_NOT_CALIBRATED: 'The interval is not calibrated',
  DATA_DOES_NOT_MATCH_EXPECTED_SNAPSHOT: 'Data differs from the expected snapshot',
}

const words = (text: string): string => text.toLowerCase().replace(/_/g, ' ')

export function flagText(flag: string): string {
  const fixed = FIXED[flag]
  if (fixed) return fixed
  const skill = /^SKILL_VS_PERSISTENCE_(NOT_POSITIVE|UNKNOWN)_(\d+MIN)$/.exec(flag)
  if (skill) {
    const horizon = skill[2].toLowerCase().replace('min', ' min')
    return skill[1] === 'UNKNOWN'
      ? `Skill against holding the last value unknown at ${horizon}`
      : `Not shown to beat holding the last value at ${horizon}`
  }
  const state = /^ANOMALY_STATE_(.+)$/.exec(flag)
  if (state) return `Detector state: ${words(state[1])}`
  const source = /^SOURCE_QUALITY_(.+)$/.exec(flag)
  if (source) return `Source quality flag: ${words(source[1])}`
  const text = words(flag)
  return text.charAt(0).toUpperCase() + text.slice(1)
}

/** Flags that say the value is not shown to beat holding the last value, by horizon in minutes. */
export function skillFlags(quality: readonly string[]): Map<number, 'NOT_POSITIVE' | 'UNKNOWN'> {
  const found = new Map<number, 'NOT_POSITIVE' | 'UNKNOWN'>()
  for (const flag of quality) {
    const match = /^SKILL_VS_PERSISTENCE_(NOT_POSITIVE|UNKNOWN)_(\d+)MIN$/.exec(flag)
    if (match) found.set(Number(match[2]), match[1] as 'NOT_POSITIVE' | 'UNKNOWN')
  }
  return found
}

/** Mean skill against holding the last value, per horizon in minutes, as the forecast route's lineage states it. */
export function skillByHorizon(lineage: Record<string, unknown>): Map<number, number> {
  const raw = lineage.skill_vs_persistence_mean_of_folds
  const found = new Map<number, number>()
  if (raw && typeof raw === 'object') {
    for (const [key, value] of Object.entries(raw)) {
      const match = /^(\d+)min$/.exec(key)
      if (match && typeof value === 'number' && Number.isFinite(value)) found.set(Number(match[1]), value)
    }
  }
  return found
}
