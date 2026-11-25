import { useEffect, useRef, useState } from 'react'
import type { ReactNode } from 'react'
import { POLL_REPLAY_MS, POLL_SLOW_MS, useResource } from '../api/client'
import type { Banner, Health, RuntimeLatest, SystemStatus } from '../api/types'
import type { Resource } from '../api/client'
import { ConnectionPill, LaneLabel, NavRailItem, ReplayBanner, ThemeToggle } from '../design/components'
import type { ConnectionState, NavGlyph } from '../design/components'
import { applyTheme, initialTheme } from '../design/theme'
import type { Theme } from '../design/theme'
import { Alarms } from '../views/Alarms'
import { Forecast } from '../views/Forecast'
import { LabNode } from '../views/LabNode'
import { Lineage } from '../views/Lineage'
import { OutageRisk } from '../views/OutageRisk'
import { Overview } from '../views/Overview'
import { SensorCards } from '../views/SensorCards'
import { localClock, replayTime } from './format'
import { hrefOf, useRoute } from './route'
import { ViewBoundary } from './ViewBoundary'
import type { Route, ViewId } from './route'
import './shell.css'

type Item = { view: ViewId; label: string; glyph: NavGlyph }
const LANES: { label: string; items: Item[] }[] = [
  {
    label: 'Layer 2 · 600 MW replay',
    items: [
      { view: 'overview', label: 'Plant Overview', glyph: 'plant' },
      { view: 'forecast', label: 'Load Forecast', glyph: 'forecast' },
      { view: 'alarms', label: 'Alarms and Decisions', glyph: 'alarms' },
      { view: 'sensor-cards', label: 'Sensor Cards', glyph: 'cards' },
    ],
  },
  { label: 'Layer 1 · Lab node', items: [{ view: 'lab-node', label: 'Live Sensor', glyph: 'live' }] },
  {
    label: 'Other sources',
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
    case 'lab-node': return <LabNode />
    case 'outage-risk': return <OutageRisk />
    case 'lineage': return <Lineage runId={route.param} />
    default: return <Overview />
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

export default function Shell() {
  const route = useRoute()
  const [theme, setTheme] = useState<Theme>(initialTheme)
  const banner = useResource<Banner>('/contract/banner', POLL_SLOW_MS)
  const health = useResource<Health>('/health', POLL_REPLAY_MS)
  const latest = useResource<RuntimeLatest>('/runtime/latest', POLL_REPLAY_MS)
  const pills = systemPills(useResource<SystemStatus>('/system/status', POLL_REPLAY_MS))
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

  const api = health.status === 'ok' && health.data.status === 'ok' ? 'online' : health.status === 'loading' ? 'checking' : 'not-connected'
  const measurement = latest.status === 'ok' ? latest.data.measurement : null
  const text = banner.status === 'ok' ? banner.data.text : banner.status === 'loading' ? 'Loading the replay banner.' : 'The replay banner text could not be loaded from the API.'

  return (
    <div className="app-root">
      <button type="button" className="app-skip t-chip" onClick={() => main.current?.focus()}>Skip to the view</button>
      <ReplayBanner
        text={text}
        fields={[
          { label: 'Replay clock', value: replayTime(measurement?.timestamp) },
          { label: 'Last updated', value: latest.status === 'ok' ? localClock(latest.at) : null },
        ]}
      >
        <ConnectionPill label="API" state={api} note={health.status === 'error' ? health.message : undefined} />
        <ConnectionPill label="Database" {...pills.database} />
        <ConnectionPill label="Replay feed" {...pills.feed} />
        <ThemeToggle theme={theme} onChange={choose} />
      </ReplayBanner>

      <div className="app-body">
        <nav className="app-rail" aria-label="Views">
          <div className="app-brand">
            <strong className="t-heading-lg">AI-SCADA</strong>
            <span className="t-caption">Read-only replay dashboard</span>
          </div>
          {LANES.map((lane) => (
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
