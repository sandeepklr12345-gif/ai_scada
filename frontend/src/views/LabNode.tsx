import { ChartFrame, ConnectionPill, NotConnected, Readout, Sheet, SourceBadge } from '../design/components'
import './views.css'

/* The Layer 1 lab node is planned hardware with no route in this API, so every element here is "not connected" and
   nothing on this page can show a number. When a route exists, this is the only place its readings may appear, and
   they are never plant data. */

const CARDS = [
  { label: 'Voltage', unit: 'V', reason: 'no route: the lab node is not connected' },
  { label: 'Current', unit: 'A', reason: 'no route: the lab node is not connected' },
  { label: 'Temperature', unit: '°C', reason: 'no route: the lab node is not connected' },
  { label: 'Pressure', unit: '', reason: 'sensor not specified yet' },
] as const

export function LabNode() {
  return (
    <div className="lab">
      <Sheet title="Live lab node" meta={<SourceBadge source="layer1" />}>
        <div className="vw-strip lab-status">
          <p className="t-heading-md">Live lab node: not connected</p>
          <ConnectionPill label="Lab node" state="not-connected" note="no route" />
          <dl className="vw-inline">
            <div><dt className="t-chip">Last seen</dt><dd><NotConnected compact reason="no source" /></dd></div>
            <div><dt className="t-chip">Device status</dt><dd><NotConnected compact reason="no source" /></dd></div>
          </dl>
        </div>
        <p className="t-body-md vw-note">Lab node readings are never plant data. They describe a bench device, not the 600 MW unit.</p>

        <div className="vw-readouts">
          {CARDS.map((card) => (
            <Readout key={card.label} label={card.label} value={null} unit={card.unit} origin="MEASURED" time={null} reason={card.reason} />
          ))}
        </div>

        <div className="vw-charts-pair">
          <ChartFrame title="Voltage and current, trend" unit="V, A" connected={false} reason="no source" />
          <ChartFrame title="Temperature and pressure, trend" unit="°C" connected={false} reason="no source" />
        </div>
        <p className="t-caption vw-note">Limit bands have no source either: no limit is stored for any lab node reading.</p>
      </Sheet>
    </div>
  )
}
