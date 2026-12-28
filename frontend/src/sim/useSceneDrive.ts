import { useEffect } from 'react'
import { setCoolerFans, setPlantDrive, setTransformerReadings } from '../components/plant/drive'
type SceneReadings = {
  running: boolean
  paused: boolean
  breaker_closed?: boolean
  tags: Record<string, number>
  valves: { cooling?: number }
  transformer?: { energised?: boolean; groups: { running: boolean }[] }
}

/** The scene moves with the simulated flows and speeds; it stands still when the plant does, and while time is paused.
    Each cooler fan turns from its group's running signal only, so a group commanded on but not running stands still. */
export function useSceneDrive(data: SceneReadings | null) {
  const t = data?.tags
  const moving = data !== null && !data.paused && data.running
  useEffect(() => {
    const share = (value: number | undefined, full: number) => (moving && Number.isFinite(value) ? Math.max(0, (value ?? 0) / full) : 0)
    setPlantDrive({
      electrical: data?.breaker_closed && data.transformer?.energised ? share(t?.gt_input_mw, 600) : 0,
      boilerLoad: share(t?.coal_flow, 300), steamFlow: share(t?.steam_flow, 2000), turbineSpeed: share(t?.turbine_speed, 3000) * 0.7,
      feedwaterFlow: share(t?.feedwater_flow, 2000), coalFlow: share(t?.coal_flow, 300), coolingFlow: share(data?.valves.cooling, 100),
    })
  }, [t, moving, data?.valves.cooling, data?.breaker_closed, data?.transformer?.energised])
  const groups = data?.transformer?.groups
  useEffect(() => {
    setTransformerReadings(t)
  }, [t])
  useEffect(() => setCoolerFans(moving && groups ? groups.map((g) => g.running) : null), [moving, groups])
  useEffect(
    () => () => {
      setTransformerReadings()
      setPlantDrive(null)
      setCoolerFans(null)
    },
    [],
  )
}
