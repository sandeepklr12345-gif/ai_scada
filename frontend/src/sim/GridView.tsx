import { useState } from 'react'
import { dataOf } from '../api/client'
import { Sheet } from '../design/components'
import { webglAvailable } from '../views/environment'
import { Plant3D } from '../views/Plant3D'
import { Section } from '../views/shared'
import { useSimState } from './client'
import type { GridState } from './client'
import { SimulatorGate } from './parts'
import { useSceneDrive } from './useSceneDrive'

function gridStatus(grid: GridState) {
  if (grid.tripped) return 'Corridor tripped after sustained overload. Restore both simulated circuits to reset.'
  if (!grid.station_available) return 'Receiving substation unavailable.'
  if (!grid.circuits.some(Boolean)) return 'Both circuits are out of service.'
  if (grid.export_mw === 0) return 'No power from the generator.'
  if (grid.trip_in_s !== null) return `Circuit overloaded. Simulated trip in ${grid.trip_in_s} s if loading persists.`
  if (grid.unserved_mw > 0.01) return 'Demand exceeds available delivery. Check feeder connections and generation.'
  return 'All feeder demand supplied.'
}

function Balance({ grid }: { grid: GridState }) {
  const rows = [
    ['Step-up transformer export', grid.export_mw],
    ['Export to the wider grid', grid.other_grid_mw],
    ['Sent to the local corridor', grid.sent_mw],
    ['Transmission loss', grid.line_loss_mw],
    ['Substation loss', grid.station_loss_mw],
    ['Feeder losses', grid.feeder_loss_mw],
    ['Delivered to customers', grid.delivered_mw],
  ] as const
  return (
    <Section title="Power balance">
      <div className="vw-scroll">
        <table className="vw-table sim-table">
          <thead><tr><th scope="col">Stage</th><th scope="col">Power (MW)</th></tr></thead>
          <tbody>{rows.map(([label, mw]) => (
            <tr key={label}><th scope="row">{label}</th><td className="t-value-md">{mw.toFixed(3)}</td></tr>
          ))}</tbody>
        </table>
      </div>
      <p className="t-caption vw-note">The simulation uses calculated export before meter errors. The wider grid takes surplus power at the sending bus.</p>
    </Section>
  )
}

export function GridView() {
  const state = useSimState()
  const [scene, setScene] = useState(webglAvailable)
  useSceneDrive(scene ? dataOf(state) : null)
  return (
    <SimulatorGate state={state}>
      {({ grid }) => grid ? (
        <div className="sim-view">
          <Sheet title="Transmission and distribution" meta="Simulated · 400 kV corridor · 400/33/11 kV substation" />
          <p role="status" className="t-heading-md">{gridStatus(grid)}</p>
          <p className="t-body-md">
            Delivered {grid.delivered_mw.toFixed(2)} MW · Unserved {grid.unserved_mw.toFixed(2)} MW ·
            Energy unserved this run {grid.unserved_mwh.toFixed(3)} MWh
          </p>
          {scene ? (
            <Plant3D grid={grid} gridFocus selection={{ id: 'StepUpTransformer' }}
              onSelect={() => { window.location.hash = '/plant' }} onFail={() => setScene(false)}
              caption="Grid simulation" />
          ) : <p className="t-caption">3D unavailable. The live tables show the network state.</p>}
          <Section title="400 kV transmission">
            <p className="t-body-md">
              {grid.circuits.map((available, index) => (
                <span key={index}>Circuit {index === 0 ? 'A' : 'B'} {available ? 'available' : 'out'} · </span>
              ))}
              {grid.amps.toFixed(1)} A per active circuit ({grid.loading_pct.toFixed(1)}% of 450 A)
              {grid.receiving_kv != null && ` · Receiving bus ${grid.receiving_kv.toFixed(2)} kV`}
            </p>
            <p className="t-caption vw-note">
              A continuous overload for 30 simulation seconds trips the corridor. <a href="#/faults">Open instructor faults</a>
            </p>
          </Section>
          <Section title="11 kV distribution">
            <div className="vw-scroll" tabIndex={0} role="region" aria-label="Feeder supply">
              <table className="vw-table sim-table">
                <thead><tr>{['Zone', 'Supply', 'Feeders', 'Demand (MW)', 'Delivered (MW)', 'Loss (MW)', 'A per feeder', 'End voltage (kV)'].map(label =>
                  <th scope="col" key={label}>{label}</th>)}</tr></thead>
                <tbody>{grid.zones.map(zone => (
                  <tr key={zone.name}>
                    <th scope="row">{zone.name}</th>
                    <td>{!zone.connected ? 'Isolated' : zone.delivered_mw === 0 ? 'Off' : zone.delivered_mw + 0.01 < zone.demand_mw ? 'Partial' : 'Supplied'}</td>
                    <td>{zone.feeders}</td><td>{zone.demand_mw}</td><td>{zone.delivered_mw.toFixed(2)}</td>
                    <td>{zone.loss_mw.toFixed(3)}</td><td>{zone.amps.toFixed(1)}</td><td>{zone.end_kv?.toFixed(2) ?? '—'}</td>
                  </tr>
                ))}</tbody>
              </table>
            </div>
          </Section>
          <Balance grid={grid} />
        </div>
      ) : <p className="t-body-md">This simulator version does not supply grid readings.</p>}
    </SimulatorGate>
  )
}
