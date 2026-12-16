import { createContext, useContext, useState } from 'react'
import type { AlarmAudio, SoundStatus } from './alarmAudio'
import { useSimState } from './client'

type Sample = ReturnType<typeof useSimState>
export const Sound = createContext<{ audio: AlarmAudio; status: SoundStatus; sample: Sample } | null>(null)

// Keep the banner and the audio monitor on the same accepted response. A failed
// request always wins, so cached data never replaces a connection failure.
export function useAlarmSample(live: boolean) {
  const current = useSimState(live)
  const [last, setLast] = useState(current)
  if (last.status === 'ok' && current.status === 'ok' &&
    (current.at < last.at || (current.data.run === last.data.run && current.data.clock_s < last.data.clock_s))) return last
  if (current !== last) setLast(current)
  return current
}

export function useBannerSample(fallback: Sample) {
  return useContext(Sound)?.sample ?? fallback
}
