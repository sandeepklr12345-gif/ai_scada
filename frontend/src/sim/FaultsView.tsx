import { Page, Section } from '../design/Operator'
import { dataOf, POLL_SLOW_MS } from '../api/client'
import '../views/views.css'
import { useSim, useSimState } from './client'
import type { SimLimits, SimState } from './client'
import { WATCH } from './notes'
import { CommandButton, SimulatorGate } from './parts'

const ONE_SHOT = 'load_rejection'
function Row({ id, title, data }: { id: string; title: string; data: SimState }) {
  const on = data.faults.includes(id)
  const watch = WATCH[id]
  return (
    <tr>
      <th scope="row" className="dx-h3">{title}</th>
      <td><span className={`dx-state dx-state--l${on ? 2 : 1} dx-small`}>{on ? 'Injected' : 'Off'}</span></td>
      <td className="dx-body">{watch?.effect}</td>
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
          <Page title="Fault injection" meta="Instructor tool. The AI sees the readings only." />
          <Section title="Faults">
            {faults === undefined ? (
              <p className="dx-small vw-loading" role="status">Loading the list of faults…</p>
            ) : (
              <div className="vw-scroll" tabIndex={0} role="region" aria-label="Faults">
                <table className="vw-table sim-table">
                  <thead>
                    <tr>{['Fault', 'State', 'What happens', 'Action'].map((text) => <th key={text} scope="col" className="dx-h3">{text}</th>)}</tr>
                  </thead>
                  <tbody>{Object.entries(faults).map(([id, title]) => <Row key={id} id={id} title={title} data={data} />)}</tbody>
                </table>
              </div>
            )}
          </Section>
        </div>
      )}
    </SimulatorGate>
  )
}
