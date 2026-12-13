import { lazy, Suspense, useEffect, useRef } from 'react'
import type { ReactNode } from 'react'
import { lockResearch, POLL_REPLAY_MS, useResearchLock, useResource } from '../api/client'
import type { Health, RuntimeLatest, SystemStatus } from '../api/types'
import type { Resource } from '../api/client'
import { StatusMenu } from '../design/components'
import type { ConnectionState } from '../design/components'
import { POLL_LOG_MS, simClock, useSim, useSimState } from '../sim/client'
import type { SimState, SimStatus } from '../sim/client'
import { CommandBar, UnitStrip } from '../sim/parts'
import { ControlsView } from '../sim/ControlsView'
import { localClock, replayTime } from './format'
import { ResearchLockScreen } from './ResearchLock'
import { hrefOf, pageTitles, researchPages, sourceOf, useRoute } from './route'
import { TopBar } from './TopBar'
import { ViewBoundary } from './ViewBoundary'
import type { Route, ViewId } from './route'
import './shell.css'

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

const RESEARCH = Object.entries(researchPages).map(([view, label]) => ({ view: view as ViewId, label }))

function View({ route }: { route: Route }): ReactNode {
  switch (route.view) {
    case 'grid': return <GridView />
    case 'forecast': return <Forecast />
    case 'alarms': return <Alarms />
    case 'sensor-cards': return <SensorCards unit={route.param} />
    case 'outage-risk': return <OutageRisk />
    case 'lineage': return <Lineage runId={route.param} />
    case 'details': return <Details />
    case 'overview': return <Overview />
    case 'controls': return <ControlsView />
    case 'trends': return <TrendsView />
    case 'sim-forecast': return <SimForecastView />
    case 'health': return <HealthView />
    case 'sim-alarms': return <SimAlarmsView />
    case 'faults': return <FaultsView />
    case 'sim-checks': return <ValidationView />
    case 'sim-details': return <SimDetailsView />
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
        <nav className="app-tabs" aria-label="Research pages">
          {RESEARCH.map((item) => (
            <a key={item.view} href={hrefOf(item.view)} aria-current={item.view === view ? 'page' : undefined}>{item.label}</a>
          ))}
        </nav>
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

/** Pages where the operator can send a command; the name field shows only there. */
const COMMAND_VIEWS: ReadonlySet<ViewId> = new Set(['controls', 'faults', 'health', 'sim-alarms'])

function SimulationStatus({ view }: { view: ViewId }) {
  const state = useSimState()
  const status = useSim<SimStatus>('status', POLL_LOG_MS)
  return (
    <div className="app-sub">
      <div className="app-sub-row">
        {state.status === 'ok' ? <UnitStrip data={state.data} /> : null}
        <Facts facts={[
          { label: 'Simulation clock', value: state.status === 'ok' ? simClock(state.data.clock_s) : null },
          { label: 'Updated', value: state.status === 'ok' ? localClock(state.at) : null },
        ]} />
        <StatusMenu items={[{ label: 'Simulator', ...simulatorPill(state, status.status === 'ok' && status.data.lagging) }]} />
      </div>
      {state.status === 'ok' && state.data.grid && view !== 'grid' && (
        state.data.grid.tripped || state.data.grid.trip_in_s !== null || state.data.grid.unserved_mw > 0.01
      ) && (
        <a className="t-body-sm" href="#/grid">
          {state.data.grid.tripped ? 'Grid corridor tripped' : state.data.grid.trip_in_s !== null
            ? 'Grid circuit overloaded' : 'Grid demand unmet'} · View grid
        </a>
      )}
      {COMMAND_VIEWS.has(view) ? <CommandBar /> : null}
    </div>
  )
}

export default function Shell() {
  const route = useRoute()
  const source = sourceOf(route.view)
  const research = useResearchLock()
  const locked = source !== 'simulation' && research.token === null
  const main = useRef<HTMLElement>(null)

  // Leaving the Research pages locks them: coming back asks for the passcode again. Moving between Research tabs does not.
  useEffect(() => {
    if (source === 'simulation') void lockResearch()
  }, [source])

  // The view changes the title and moves focus to the view; the first load leaves focus where the browser puts it, at the top.
  const shown = useRef<ViewId | null>(null)
  useEffect(() => {
    document.title = `${pageTitles[route.view]} · AI-SCADA`
    if (shown.current !== null && shown.current !== route.view) main.current?.focus({ preventScroll: true })
    shown.current = route.view
  }, [route.view])

  return (
    <div className="dx app-root">
      <TopBar view={route.view} skipLabel="Skip to the view" onSkip={() => main.current?.focus()} />
      {source === 'simulation' ? <SimulationStatus view={route.view} /> : locked ? null : <ReplayStatus view={route.view} />}
      <main className="app-main" ref={main} tabIndex={-1} aria-labelledby="view-title">
        <h1 id="view-title" className="ds-visually-hidden">{pageTitles[route.view]}</h1>
        {/* Nothing of a Research page mounts while locked, so it asks the API for nothing. */}
        {locked ? <ResearchLockScreen reason={research.reason} /> : (
          <ViewBoundary key={route.view}>
            <Suspense fallback={<p role="status">Loading {pageTitles[route.view]}...</p>}>
              <View route={route} />
            </Suspense>
          </ViewBoundary>
        )}
      </main>
    </div>
  )
}
