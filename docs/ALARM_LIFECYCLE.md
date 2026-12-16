# Investigating simulator alarms

The banner shows a unit trip first, then the highest-priority active alarm. Within a priority it shows unacknowledged alarms first. Acknowledgement records that an operator has seen an alarm. Its severity stays visible while the condition remains active.

**Investigate** opens the alarm or first trip cause. **Locate** opens the mapped machine when available. Neither action sends a command. The alarm table filters individual rows. Select a row for the limit and available history from up to ten minutes before onset. The chart leaves gaps for stale readings. A cleared alarm retains the reading at clearance until acknowledged or replaced. The event log retains the chronology.

## Simulator contract

- In `/sim/state`, each alarm and `first_out` carries an integer `occurrence` from the run's event sequence. The identity includes the run, event kind, rule ID and occurrence. A trip has no separate acknowledgement command.
- The simulator may supply an `incident` containing subsystem, fault and fault occurrence. The first supported link pairs `gt_no_cooler` and `gt_cooler_not_running` under the same `cooler_supply_lost` event. At each onset the loss must cover the alarm timer, with cooling commanded, no group running and no competing group failure. Other alarms remain separate. There is no group acknowledgement.
- An authorised client sends `acknowledge` with arguments `{alarm, run, occurrence}`. The simulator checks the identity under the command lock. A changed or already acknowledged occurrence returns a refusal in the audit log. Older clients can still send `{alarm}` alone. That legacy form cannot guard against a recurrence between reading and submitting. Deploy the updated simulator and dashboard together.
- Only a successful response with `result=ACCEPTED` confirms a command. For an unknown outcome, review the command log before retrying. Advice remains read-only until an authorised human makes a decision.

## Browser review on an isolated simulator

1. As a guest, navigate from an alarm to its machine and investigation using the keyboard. Verify the trend dialog, Escape and focus return. Check the critical message remains visible in the dialog.
2. Use the instructor's cooler supply loss scenario. Check both individual rows, acknowledge one as an operator, and confirm the other remains new. Clear and repeat the fault. Check the new occurrence and command log.
3. Check a trip without an alarm, a disconnected simulator and an expired session. Verify that switching to historical research hides the live banner and returning restores the current state.

## Critical alarm sound

The simulator dashboard synthesises two short sine tones locally (660 Hz then 520 Hz, repeated every three seconds). An eligible click or keypress unlocks browser audio. **Enable sound** retries blocked playback. Browser permission and device volume still determine audibility. Visual notices remain independent of audio.

- Only a new, unacknowledged live alarm with severity `CRITICAL` or `HUMAN_ONLY`, a verified escalation, or a new unit trip with a first-out event can sound. Each requires a simulator run and a valid event sequence. The current configured threshold alarms are warnings. A grid sequence message, AI recommendation or historical decision cannot ring.
- The first snapshot, a changed run and reconnection establish a silent baseline. After a failed request, a hidden tab or 3.5 seconds without fresh state, sound stops. A return to monitoring never plays accumulated alarms.
- **Silence** stops the current group of tones locally. The operator still sees all active conditions. A new, independent critical occurrence can ring. Confirmed acknowledgement or clearance removes only that occurrence. Resetting a trip ends its eligibility.
- **Mute** or **Sound on** turns off audio for future events. **Sound off** turns it back on. Only the mute preference is saved, when browser storage permits. Visible tabs coordinate a single cadence with Web Locks. Without Web Locks, only a focused tab plays. Switching to research releases the audio context.

### Listening review before release

Use an isolated simulator with an authorised test account. Verify that opening an existing trip is silent. After enabling sound, verify a new simulated unit trip produces a restrained pair of tones and that **Silence** works in both the dashboard and an enlarged trend dialog. Confirm continued visibility and no command audit entry for local silence. Repeat with playback blocked, then with two visible tabs. Check mute, tab hiding and return from research for duplicate tones or replay.
