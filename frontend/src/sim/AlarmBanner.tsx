import type { Resource } from '../api/client'
import { EQUIPMENT } from '../views/plantData'
import { Silence } from './AlarmSound'
import { useBannerSample } from './soundContext'
import { activeNotice } from './alarmModel'
import type { AlarmJump } from './alarmModel'
import type { SimState } from './client'

type Props = { state: Resource<SimState>; onJump?: (jump: AlarmJump) => void }

/** Render text inside an open simulator dialog too, where the shell is inert. */
export function AlarmBanner({ state: fallback, onJump }: Props) {
  const state = useBannerSample(fallback)
  if (state.status === 'loading' || state.status === 'idle') return null
  if (state.status !== 'ok' || !state.data.running) {
    return <div className="sim-banner" role="status">Alarm monitoring unavailable. Current conditions are unknown.</div>
  }
  const { run } = state.data
  const notice = activeNotice(state.data)
  if (!notice || (!onJump && notice.level !== 3)) return null
  const { alarm, equipment, count, label, title, level, guidance } = notice
  return (
    <div className="sim-banner" data-level={level}>
      <div role={level === 3 ? 'alert' : 'status'} aria-atomic="true">
        {level === 3 && <svg aria-hidden="true" className="sim-critical-icon" viewBox="0 0 24 24"><path d="M12 3 2 21h20zM12 9v5m0 2v2" /></svg>}
        {onJump ? (
          <a href="#/sim-alarms" onClick={event => {
            if (event.ctrlKey || event.metaKey || event.shiftKey || event.altKey) return
            event.preventDefault()
            onJump({ view: 'sim-alarms', occurrence: notice.key, run })
          }}><strong>{label} · {title}</strong></a>
        ) : <strong>{label} · {title}</strong>}
        {alarm && <span> · {alarm.acknowledged ? 'Acknowledged' : 'New'}</span>}
        {count > 0 && <span> · {count} other active {count === 1 ? 'alarm' : 'alarms'}</span>}
        <span className="sim-guidance">{guidance}</span>
      </div>
      {level === 3 && <Silence />}
      {onJump && <div className="sim-buttons">
        {equipment && <button className="dx-btn" type="button" onClick={() => onJump({ view: 'plant', machine: equipment, run })}>
          Locate {EQUIPMENT[equipment].title}
        </button>}
        <button type="button" className="dx-btn" onClick={() => onJump({ view: 'sim-alarms', occurrence: notice.key, run })}>Investigate</button>
      </div>}
    </div>
  )
}
