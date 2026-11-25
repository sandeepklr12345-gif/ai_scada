import { dataOf, POLL_SLOW_MS } from '../api/client'
import { OriginChip, Sheet, SourceBadge } from '../design/components'
import { Section } from '../views/shared'
import '../views/views.css'
import { useSim, useSimState } from './client'
import type { SimLimits, SimState } from './client'
import { CommandBar, CommandButton, SimulatorGate, UnitStrip } from './parts'

const ONE_SHOT = 'load_rejection'
/** What to watch for each fault. The simulator's own settings decide what happens. */
const WATCH: Record<string, { effect: string; end: string; ai: string }> = {
  tube_leak: { effect: 'Steam is lost: more feedwater than steam, drum level falls. Grows over 15 min.', end: 'Clear it, or maintenance on the boiler', ai: 'Reads like boiler wear' },
  bearing_wear: { effect: 'Turbine vibration and bearing temperature rise. Grows over 15 min.', end: 'Clear it, or maintenance on the turbine', ai: 'Reads like turbine wear' },
  condenser_fouling: { effect: 'Condenser pressure rises. Grows over 15 min.', end: 'Clear it, or maintenance on the condenser', ai: 'Reads like condenser wear' },
  mill_blockage: { effect: 'Less coal reaches the boiler, steam pressure falls. Grows over 5 min.', end: 'Clear it, or maintenance on the mill', ai: 'Not in the training data' },
  sensor_drift: { effect: 'The steam temperature shows up to 25 °C too low, so spray is cut back. Grows over 10 min.', end: 'Clear it', ai: 'Not in the training data' },
  stuck_governor: { effect: 'The turbine valve stays where it is; load no longer follows.', end: 'Clear it, or maintenance on the turbine', ai: 'Not in the training data' },
  stuck_feedwater: { effect: 'The feedwater valve stays where it is; drum level drifts when the load moves.', end: 'Clear it, or maintenance on the pump', ai: 'Not in the training data' },
  load_rejection: { effect: 'The generator breaker opens at once and the turbine speeds up.', end: 'Happens once; synchronise again with a start', ai: 'The AI does not read a unit off the grid' },
}

function Row({ id, title, data }: { id: string; title: string; data: SimState }) {
  const on = data.faults.includes(id)
  const watch = WATCH[id]
  return (
    <tr>
      <th scope="row" className="t-heading-md">{title}</th>
      <td><span className={`ds-severity ds-severity--l${on ? 2 : 1} t-chip`}>{on ? 'INJECTED' : 'OFF'}</span></td>
      <td className="t-body-md">{watch?.effect}</td>
      <td className="t-body-sm">{watch?.end}</td>
      <td className="t-body-sm">{watch?.ai}</td>
      <td>
        {id === ONE_SHOT ? (
          <CommandButton label="Open breaker" name={`Inject: ${title}`} action="fault" args={{ fault: id, on: true }} kind="danger" blocked={data.breaker_closed ? null : 'The breaker is already open'} />
        ) : on ? (
          <CommandButton label="Clear" name={`Clear: ${title}`} action="fault" args={{ fault: id, on: false }} />
        ) : (
          <CommandButton label="Inject" name={`Inject: ${title}`} action="fault" args={{ fault: id, on: true }} kind="danger" />
        )}
      </td>
    </tr>
  )
}

export function FaultsView() {
  const state = useSimState()
  const faults = dataOf(useSim<SimLimits>('limits', POLL_SLOW_MS))?.faults
  return (
    <SimulatorGate state={state}>
      {(data) => (
        <div className="sim-view">
          <Sheet title="Fault Injection" meta={<SourceBadge source="sim" />}>
            <UnitStrip data={data} />
            <CommandBar />
          </Sheet>
          <p className="t-body-md vw-note"><strong>Instructor tool.</strong> It disturbs the simulated plant and nothing else. Each fault is written to the log with the name above. The AI is not told which fault is on; it sees the readings only.</p>
          <Section title="Faults" aside={<OriginChip origin="SIMULATED" />}>
            {faults === undefined ? (
              <p className="t-caption vw-loading" role="status">Loading the list of faults…</p>
            ) : (
              <div className="vw-scroll" tabIndex={0} role="region" aria-label="Faults">
                <table className="vw-table sim-table">
                  <thead>
                    <tr>{['Fault', 'State', 'What happens', 'How it ends', 'What the AI can know', 'Action'].map((text) => <th key={text} scope="col" className="t-heading-md">{text}</th>)}</tr>
                  </thead>
                  <tbody>{Object.entries(faults).map(([id, title]) => <Row key={id} id={id} title={title} data={data} />)}</tbody>
                </table>
              </div>
            )}
            <p className="t-caption vw-note">
              Times are simulation time, so they pass faster at 10x and 60x. Size and speed of every fault are assumptions.{' '}
              <a className="vw-link" href="#/sim-alarms">Alarms and Log</a> shows what followed; <a className="vw-link" href="#/health">Machine Health</a> shows what the AI makes of it.
            </p>
          </Section>
        </div>
      )}
    </SimulatorGate>
  )
}
