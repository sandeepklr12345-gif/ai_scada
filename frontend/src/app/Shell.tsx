import { Learning } from '../learn/Learning'
import { lazy, Suspense, useEffect, useRef, useState } from 'react'
import type { ReactNode } from 'react'
import { lockResearch, POLL_REPLAY_MS, useResearchLock, useResource } from '../api/client'
import type { Health, RuntimeLatest, SystemStatus } from '../api/types'
import type { Resource } from '../api/client'
import { StatusMenu } from '../design/components'
import type { ConnectionState } from '../design/components'
import { POLL_LOG_MS, simClock, useCommandDesk, useSim, useSimState } from '../sim/client'
import type { SimState, SimStatus } from '../sim/client'
import { AlarmSound } from '../sim/AlarmSound'
import { AlarmBanner } from '../sim/AlarmBanner'
import type { AlarmJump } from '../sim/alarmModel'
import { CommandBar, EmergencyStop, UnitStrip } from '../sim/parts'
import { HomeView } from '../home/HomeView'
import { ControlsView } from '../sim/ControlsView'
import { localClock, replayTime } from './format'
import { ResearchLockScreen } from './ResearchLock'
import { hrefOf, parseRoute, pageTitles, sourceOf, useRoute } from './route'
import { TopBar } from './TopBar'
import { ViewBoundary } from './ViewBoundary'
import type { Route, ViewId } from './route'
import './shell.css'

const Replay = lazy(() => import('../learn/Replay').then(m => ({ default: m.Replay })))
const SimDetailsView = lazy(() => import('../sim/DetailsView').then((m) => ({ default: m.SimDetailsView })))
const FaultsView = lazy(() => import('../sim/FaultsView').then((m) => ({ default: m.FaultsView })))
const HealthView = lazy(() => import('../sim/HealthView').then((m) => ({ default: m.HealthView })))
const GridView = lazy(() => import('../sim/GridView').then((m) => ({ default: m.GridView })))
const PlantView = lazy(() => import('../sim/PlantView').then((m) => ({ default: m.PlantView })))
const SimAlarmsView = lazy(() => import('../sim/SimAlarmsView').then((m) => ({ default: m.SimAlarmsView })))
const TrendsView = lazy(() => import('../sim/TrendsView').then((m) => ({ default: m.TrendsView })))
const SimForecastView = lazy(() => import('../sim/ForecastView').then((m) => ({ default: m.SimForecastView })))
const ValidationView = lazy(() => import('../sim/ValidationView').then((m) => ({ default: m.ValidationView })))
const Alarms = lazy(() => import('../views/Alarms').then((m) => ({ default: m.Alarms })))
const Details = lazy(() => import('../views/Details').then((m) => ({ default: m.Details })))
const Forecast = lazy(() => import('../views/Forecast').then((m) => ({ default: m.Forecast })))
const Lineage = lazy(() => import('../views/Lineage').then((m) => ({ default: m.Lineage })))
const OutageRisk = lazy(() => import('../views/OutageRisk').then((m) => ({ default: m.OutageRisk })))
const Overview = lazy(() => import('../views/Overview').then((m) => ({ default: m.Overview })))
const SensorCards = lazy(() => import('../views/SensorCards').then((m) => ({ default: m.SensorCards })))

function View({ route, jump }: { route: Route; jump: AlarmJump | null }): ReactNode {
  switch (route.view) {
    case 'practice': return <Replay mode="practice" />
    case 'demo': return <Replay mode="demo" />
    case 'home': return <HomeView />
    case 'grid': return <GridView />
    case 'forecast': return <Forecast />
    case 'alarms': return <Alarms />
    case 'sensor-cards': return <SensorCards unit={route.param} />
    case 'outage-risk': return <OutageRisk />
    case 'lineage': return <Lineage runId={route.param} />
    case 'details': return <Details />
    case 'overview': return <Overview />
    case 'controls': return <ControlsView />
    case 'trends': return <TrendsView target={route.param} />
    case 'sim-forecast': return <SimForecastView />
    case 'health': return <HealthView />
    case 'sim-alarms': return <SimAlarmsView jump={jump?.view === 'sim-alarms' ? jump : undefined} />
    case 'faults': return <FaultsView />
    case 'sim-checks': return <ValidationView />
    case 'sim-details': return <SimDetailsView />
    default: return <PlantView jump={jump?.view === 'plant' ? jump : undefined} />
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

type Fact = { label: string; value: string | null }

function Facts({ facts }: { facts: Fact[] }) {
  return (
    <dl className="app-facts">
      {facts.map((fact) => (
        <div key={fact.label}>
          <dt>{fact.label}</dt>
          <dd className="t-value-sm">{fact.value ?? 'not received'}</dd>
        </div>
      ))}
    </dl>
  )
}

/** Only the status line of the shown source exists, so only the service behind it is asked. */
function ReplayStatus({ view }: { view: ViewId }) {
  const health = useResource<Health>('/health', POLL_REPLAY_MS)
  const latest = useResource<RuntimeLatest>('/runtime/latest', POLL_REPLAY_MS)
  const pills = systemPills(useResource<SystemStatus>('/system/status', POLL_REPLAY_MS))
  const api = health.status === 'ok' && health.data.status === 'ok' ? 'online' : health.status === 'loading' ? 'checking' : 'not-connected'
  const measurement = latest.status === 'ok' ? latest.data.measurement : null
  return (
    <div className="app-sub">
      <div className="app-sub-row">
        {/* The overview carries its own replay clock, next to the plant it dates. */}
        {view === 'overview' ? <span className="app-sub-push" /> : (
          <Facts facts={[
            { label: 'Replay clock', value: replayTime(measurement?.timestamp) },
            { label: 'Updated', value: latest.status === 'ok' ? localClock(latest.at) : null },
          ]} />
        )}
        <StatusMenu
          items={[
            { label: 'API', state: api, note: health.status === 'error' ? health.message : undefined },
            { label: 'Database', ...pills.database },
            { label: 'Replay feed', ...pills.feed },
          ]}
        />
        <button type="button" className="ds-button" onClick={() => void lockResearch()} title="Lock the Research pages again in this tab">Lock</button>
      </div>
    </div>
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

/** Keep sign-in forms on command pages. Signed-in users can sign out from any simulator view. */
const COMMAND_VIEWS: ReadonlySet<ViewId> = new Set(['controls', 'faults', 'health', 'sim-alarms'])

function SimulationStatus({ view, onJump }: { view: ViewId; onJump: (jump: AlarmJump) => void }) {
  const state = useSimState()
  const { operator } = useCommandDesk()
  const status = useSim<SimStatus>('status', POLL_LOG_MS)
  return <>
    <AlarmBanner state={state} onJump={onJump} />
    <div className="app-sub">
      <div className="app-sub-row">
        {state.status === 'ok' && state.data.running ? <UnitStrip data={state.data} /> : null}
        {!operator && !COMMAND_VIEWS.has(view) && <span className="app-guest">Read-only</span>}
        {operator && view !== 'controls' && state.status === 'ok' && state.data.running && (
          <EmergencyStop key={`${view}-${state.data.run}-${operator.id}-${state.data.state}`} state={state.data.state} />
        )}
        <Facts facts={[
          { label: 'Simulation clock', value: state.status === 'ok' ? simClock(state.data.clock_s) : null },
          { label: 'Updated', value: state.status === 'ok' ? localClock(state.at) : null },
        ]} />
        <StatusMenu items={[{ label: 'Simulator', ...simulatorPill(state, status.status === 'ok' && status.data.lagging) }]} />
      </div>
      {state.status === 'ok' && state.data.running && state.data.grid && view !== 'grid' && (
        state.data.grid.tripped || state.data.grid.trip_in_s !== null || state.data.grid.unserved_mw > 0.01
      ) && (
        <a className="dx-link dx-small" href="#/grid">
          {state.data.grid.tripped ? 'Grid corridor tripped' : state.data.grid.trip_in_s !== null
            ? 'Grid circuit overloaded' : 'Grid demand unmet'} · View grid
        </a>
      )}
      {operator || COMMAND_VIEWS.has(view) ? <CommandBar /> : null}
    </div>
  </>
}

export default function Shell() {
  const route = useRoute()
  const [jump, setJump] = useState<AlarmJump | null>(null)
  function navigate(next: AlarmJump) {
    window.location.hash = hrefOf(next.view)
    setJump(next)
  }
  useEffect(() => {
    const clear = () => {
      const view = parseRoute(window.location.hash).view
      setJump(current => current?.view === view ? current : null)
    }
    window.addEventListener('hashchange', clear)
    return () => window.removeEventListener('hashchange', clear)
  }, [])
  const source = sourceOf(route.view)
  const research = useResearchLock()
  const locked = source === 'replay' && research.token === null
  const main = useRef<HTMLElement>(null)

  // Leaving the Research pages locks them: coming back asks for the passcode again. Moving between Research tabs does not.
  useEffect(() => {
    if (source !== 'replay') void lockResearch()
  }, [source])

  // Preserve first-load focus. Route changes include encoded research parameters.
  const shown = useRef<Route | null>(null)
  useEffect(() => {
    document.title = `${pageTitles[route.view]} · AI-SCADA`
    if (shown.current !== null && shown.current !== route && !main.current?.contains(document.activeElement)) main.current?.focus({ preventScroll: true })
    shown.current = route
  }, [route])

  return (
    <div className="dx app-root">
      <AlarmSound live={source === 'simulation'}>
        <Learning live={source === 'simulation'}>
          <TopBar view={route.view} skipLabel="Skip to the view" onSkip={() => main.current?.focus()}
            status={source === 'simulation' ? <SimulationStatus view={route.view} onJump={navigate} />
                : source === 'lesson' ? <div className="app-sub lesson-source">
                  <strong>{route.view === 'demo' ? 'Demo replay' : 'Practice replay'}</strong>
                  <span>Live monitoring and sound are off in this tab. The simulator keeps running.</span>
                  <a className="dx-link" href="#/home">Return to live plant</a>
                </div> : locked ? null : <ReplayStatus view={route.view} />} />
          <main className="app-main" ref={main} tabIndex={-1} aria-labelledby="view-title">
            <h1 id="view-title" className="ds-visually-hidden">{pageTitles[route.view]}</h1>
            {/* Nothing of a Research page mounts while locked, so it asks the API for nothing. */}
            {locked ? <ResearchLockScreen reason={research.reason} /> : (
              <ViewBoundary key={route.view}>
                <Suspense fallback={<p role="status">Loading {pageTitles[route.view]}...</p>}>
                  <View route={route} jump={jump} />
                </Suspense>
              </ViewBoundary>
            )}
          </main>
        </Learning>
      </AlarmSound>
    </div>
  )
}
