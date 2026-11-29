import type { Level } from '../design/components'

/* What each level asks of a person. These are the decision engine's rules (scripts/decision_support/decision_engine.py),
   written out once here; the list of levels itself comes from GET /models. */
export const ASKS: Record<string, { level: Level; text: string; short: string }> = {
  LEVEL_1: { level: 1, short: 'Automatic, not logged.', text: 'Automatic. Nobody is asked, and the event is never stored, so it never appears in the log.' },
  LEVEL_2: { level: 2, short: 'A person approves first.', text: 'Approval required. A person approves before anything acts. Also the level used when no detector state is available, which is the case for the 600 MW unit.' },
  LEVEL_3: { level: 3, short: 'A person decides; the system only informs.', text: 'Human only. A persistent detection at or above the threshold: a person decides, the system only informs.' },
}
