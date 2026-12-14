import { useContext, useEffect, useState } from 'react'
import type { ReactNode } from 'react'
import { AlarmAudio, initialSound } from './alarmAudio'
import { Sound, useAlarmSample } from './soundContext'

export function AlarmSound({ live, children }: { live: boolean; children: ReactNode }) {
  const [status, setStatus] = useState(initialSound)
  const [audio] = useState(() => new AlarmAudio(setStatus))
  const sample = useAlarmSample(live)
  useEffect(() => live ? audio.attach() : undefined, [live, audio])
  useEffect(() => { if (live) audio.observe(sample) }, [live, audio, sample])
  return <Sound.Provider value={live ? { audio, status, sample } : null}>{children}</Sound.Provider>
}

export function SoundControls() {
  const sound = useContext(Sound)
  if (!sound) return null
  const { audio, status: { playback, stale, elsewhere } } = sound
  const enabled = playback !== 'muted'
  const ready = playback === 'ready'
  const message = playback === 'unsupported' ? 'Audio unavailable' : playback === 'blocked' ? 'Audio blocked'
    : elsewhere ? 'Another tab has audio priority' : ready && stale ? 'Audio monitoring paused' : null
  return <div className="sim-sound" data-sound-control="">
    <button type="button" className="dx-btn" aria-pressed={enabled} aria-label="Critical alarm sound"
      onClick={audio.toggle} title={enabled ? 'Mute critical alarm sound' : 'Turn on sound for new critical alarms'}>
      <svg aria-hidden="true" viewBox="0 0 24 24">
        <path d="M3 9h4l6-5v16l-6-5H3z" />
        <path d={ready && !stale && !elsewhere ? 'M16 9q3 3 0 6M19 6q6 6 0 12' : 'M16 9l6 6m0-6-6 6'} />
      </svg>
      {!enabled ? 'Sound off' : ready && !stale && !elsewhere ? 'Sound on' : 'Mute'}
    </button>
    <span role="status" className="dx-small">{message}</span>
    {(playback === 'waiting' || playback === 'blocked') &&
      <button type="button" className="dx-btn" onClick={audio.enable}>Enable sound</button>}
  </div>
}

export function Silence() {
  const sound = useContext(Sound)
  if (!sound?.status.ringing) return null
  return <button className="dx-btn" type="button" onClick={sound.audio.silence}
    title="Stop the current tones in this tab without acknowledging any alarms">Silence</button>
}
