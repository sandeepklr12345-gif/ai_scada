import { useEffect, useRef, useState } from 'react'
import type { ReactNode } from 'react'
import { POLL_REPLAY_MS, POLL_SLOW_MS, useResource } from '../api/client'
import type { Banner, Health, RuntimeLatest, SystemStatus } from '../api/types'
import type { Resource } from '../api/client'
import { LaneLabel, StatusMenu, NavRailItem, ReplayBanner, SimulationBanner, ThemeToggle } from '../design/components'
import type { ConnectionState, NavGlyph } from '../design/components'
import { applyTheme, initialTheme } from '../design/theme'
import { POLL_LOG_MS, simClock, useSim, useSimState } from '../sim/client'
import type { SimState, SimStatus } from '../sim/client'
import { ControlsView } from '../sim/ControlsView'
import { FaultsView } from '../sim/FaultsView'
import { HealthView } from '../sim/HealthView'
import { PlantView } from '../sim/PlantView'
import { SimAlarmsView } from '../sim/SimAlarmsView'
import { TrendsView } from '../sim/TrendsView'
import type { Theme } from '../design/theme'
import { Alarms } from '../views/Alarms'
import { Forecast } from '../views/Forecast'
import { Lineage } from '../views/Lineage'
import { OutageRisk } from '../views/OutageRisk'
import { Overview } from '../views/Overview'
import { SensorCards } from '../views/SensorCards'
import { localClock, replayTime } from './format'
import { hrefOf, sourceOf, useRoute } from './route'
import { ViewBoundary } from './ViewBoundary'
import type { Route, SourceId, ViewId } from './route'
import './shell.css'

type Item = { view: ViewId; label: string; glyph: NavGlyph }
type Lane = { label: string; source: SourceId; items: Item[] }
const LANES: Lane[] = [
  {
    label: 'Simulated plant',
    source: 'simulation',
    items: [
      { view: 'plant', label: 'Plant', glyph: 'plant' },
      { view: 'controls', label: 'Controls', glyph: 'controls' },
      { view: 'trends', label: 'Trends', glyph: 'trends' },
      { view: 'health', label: 'Machine Health', glyph: 'health' },
      { view: 'sim-alarms', label: 'Alarms and Log', glyph: 'alarms' },
      { view: 'faults', label: 'Fault Injection', glyph: 'faults' },
    ],
  },
  {
    label: 'Layer 2 · 600 MW replay',
    source: 'replay',
    items: [
      { view: 'overview', label: 'Plant Overview', glyph: 'plant' },
      { view: 'forecast', label: 'Load Forecast', glyph: 'forecast' },
      { view: 'alarms', label: 'Alarms and Decisions', glyph: 'alarms' },
      { view: 'sensor-cards', label: 'Sensor Cards', glyph: 'cards' },
    ],
  },
  {
    label: 'Other sources',
    source: 'replay',
    items: [
      { view: 'outage-risk', label: 'Outage Risk', glyph: 'outage' },
      { view: 'lineage', label: 'Lineage', glyph: 'lineage' },
    ],
  },
]
const TITLES: Record<ViewId, string> = Object.fromEntries(LANES.flatMap((lane) => lane.items.map((item) => [item.view, item.label]))) as Record<ViewId, string>

function View({ route }: { route: Route }): ReactNode {
  switch (route.view) {
    case 'forecast': return <Forecast />
    case 'alarms': return <Alarms />
    case 'sensor-cards': return <SensorCards unit={route.param} />
    case 'outage-risk': return <OutageRisk />
    case 'lineage': return <Lineage runId={route.param} />
    case 'overview': return <Overview />
    case 'controls': return <ControlsView />
    case 'trends': return <TrendsView />
    case 'health': return <HealthView />
    case 'sim-alarms': return <SimAlarmsView />
    case 'faults': return <FaultsView />
    default: return <PlantView />
  }
}

type Pill = { state: ConnectionState; note?: string; hint?: string }

/** What the API can see itself: whether the database answers, and whether rows are being stored. The MQTT broker is not tested. */
function systemPills(system: Resource<SystemStatus>): { database: Pill; feed: Pill } {
  if (system.status === 'error') {
    const unknown: Pill = { state: 'unknown', hint: `status not received: ${system.message}` }
    return { database: unknown, feed: unknown }
  }
  if (system.status !== 'ok') return { database: { state: 'checking' }, feed: { state: 'checking' } }
  const { database, feed } = system.data
  const hint = feed.what_this_is
  const minutes = Math.round(feed.window_seconds / 60)
  const feedPills: Record<SystemStatus['feed']['state'], Pill> = {
    UPDATING: { state: 'updating', hint },
    IDLE: { state: 'idle', note: `no new row in ${minutes} min`, hint },
    WATCHING: { state: 'checking', hint },
    UNKNOWN: { state: 'unknown', hint: `The database is not answering. ${hint}` },
  }
  return {
    database: database.state === 'ONLINE' ? { state: 'online' } : { state: 'not-connected', hint: `The database did not answer the API (${database.detail ?? 'no detail'}).` },
    feed: feedPills[feed.state],
  }
}

/** Only the header of the shown source exists, so only the service behind it is asked. */
function ReplayHeader({ children }: { children: ReactNode }) {
  const banner = useResource<Banner>('/contract/banner', POLL_SLOW_MS)
  const health = useResource<Health>('/health', POLL_REPLAY_MS)
  const latest = useResource<RuntimeLatest>('/runtime/latest', POLL_REPLAY_MS)
  const pills = systemPills(useResource<SystemStatus>('/system/status', POLL_REPLAY_MS))
  const api = health.status === 'ok' && health.data.status === 'ok' ? 'online' : health.status === 'loading' ? 'checking' : 'not-connected'
  const measurement = latest.status === 'ok' ? latest.data.measurement : null
  const text = banner.status === 'ok' ? banner.data.text : banner.status === 'loading' ? 'Loading the replay banner.' : 'The replay banner text could not be loaded from the API.'
  return (
    <ReplayBanner
      text={text}
      fields={[
        { label: 'Replay clock', value: replayTime(measurement?.timestamp) },
        { label: 'Last updated', value: latest.status === 'ok' ? localClock(latest.at) : null },
      ]}
    >
      <StatusMenu
        items={[
          { label: 'API', state: api, note: health.status === 'error' ? health.message : undefined },
          { label: 'Database', ...pills.database },
          { label: 'Replay feed', ...pills.feed },
        ]}
      >
        {children}
      </StatusMenu>
    </ReplayBanner>
  )
}

/** The simulator answers, and whether its plant is moving. A plant that stopped by itself must not look like a quiet one. */
function simulatorPill(state: Resource<SimState>, lagging: boolean): Pill {
  if (state.status === 'error') return { state: 'not-connected', hint: `The simulator does not answer: ${state.message}` }
  if (state.status !== 'ok') return { state: 'checking' }
  const { running, fault, paused } = state.data
  if (!running) return { state: 'unknown', note: 'plant stopped', hint: `The simulator answers, but its plant is not being stepped${fault ? ` (${fault})` : ''}. Restart the simulator.` }
  if (paused) return { state: 'idle', note: 'paused' }
  return { state: 'online', note: lagging ? 'running behind' : undefined }
}

const SIM_TEXT = 'Simulated plant. No real unit, sensor or controller is connected, and no value here was measured.'

function SimulationHeader({ children }: { children: ReactNode }) {
  const state = useSimState()
  const status = useSim<SimStatus>('status', POLL_LOG_MS)
  return (
    <SimulationBanner
      text={status.status === 'ok' ? status.data.note : SIM_TEXT}
      fields={[
        { label: 'Simulation clock', value: state.status === 'ok' ? simClock(state.data.clock_s) : null },
        { label: 'Last updated', value: state.status === 'ok' ? localClock(state.at) : null },
      ]}
    >
      <StatusMenu items={[{ label: 'Simulator', ...simulatorPill(state, status.status === 'ok' && status.data.lagging) }]}>{children}</StatusMenu>
    </SimulationBanner>
  )
}

export default function Shell() {
  const route = useRoute()
  const source = sourceOf(route.view)
  const [theme, setTheme] = useState<Theme>(initialTheme)
  const main = useRef<HTMLElement>(null)

  const choose = (next: Theme) => {
    applyTheme(next)
    setTheme(next)
  }

  // The view changes the title and moves focus to the view; the first load leaves focus where the browser puts it, at the top.
  const shown = useRef<ViewId | null>(null)
  useEffect(() => {
    document.title = `${TITLES[route.view]} · AI-SCADA`
    if (shown.current !== null && shown.current !== route.view) main.current?.focus({ preventScroll: true })
    shown.current = route.view
  }, [route.view])

  const Header = source === 'simulation' ? SimulationHeader : ReplayHeader
  return (
    <div className="app-root">
      <button type="button" className="app-skip t-chip" onClick={() => main.current?.focus()}>Skip to the view</button>
      <Header><ThemeToggle theme={theme} onChange={choose} /></Header>

      <div className="app-body">
        <nav className="app-rail" aria-label="Views">
          <div className="app-brand">
            <a className="t-heading-lg app-home" href="#/home">AI-SCADA</a>
            <span className="t-caption">{source === 'simulation' ? 'Simulated plant dashboard' : 'Read-only replay dashboard'}</span>
          </div>
          <div className="app-source">
            <div className="ds-toggle" role="group" aria-label="Data source">
              <a href={hrefOf('plant')} aria-current={source === 'simulation' ? 'true' : undefined} className={source === 'simulation' ? 'is-on' : ''} title="Simulated plant">Sim<span>ulation</span></a>
              <a href={hrefOf('overview')} aria-current={source === 'replay' ? 'true' : undefined} className={source === 'replay' ? 'is-on' : ''} title="Historical replay of the 600 MW file">Replay</a>
            </div>
          </div>
          {LANES.filter((lane) => lane.source === source).map((lane) => (
            <div key={lane.label}>
              <LaneLabel>{lane.label}</LaneLabel>
              {lane.items.map((item) => (
                <NavRailItem key={item.view} label={item.label} glyph={item.glyph} href={hrefOf(item.view)} active={route.view === item.view} />
              ))}
            </div>
          ))}
        </nav>
        <main className="app-main" ref={main} tabIndex={-1} aria-labelledby="view-title">
          <h1 id="view-title" className="ds-visually-hidden">{TITLES[route.view]}</h1>
          <ViewBoundary key={route.view}>
            <View route={route} />
          </ViewBoundary>
        </main>
      </div>
    </div>
  )
}
