import type { Level } from '../design/components'

/* What each level asks of a person. These are the decision engine's rules (scripts/decision_support/decision_engine.py),
   written out once here; the list of levels itself comes from GET /models. */
export const ASKS: Record<string, { level: Level; text: string; short: string }> = {
  LEVEL_1: { level: 1, short: 'No review requested.', text: 'Within the replay threshold. No review event is stored and no command is sent.' },
  LEVEL_2: { level: 2, short: 'A person approves first.', text: 'Review the power deviation or missing history. Approval records a decision only.' },
  LEVEL_3: { level: 3, short: 'A person decides; the system only informs.', text: 'Human only. A persistent detection at or above the threshold: a person decides, the system only informs.' },
}
