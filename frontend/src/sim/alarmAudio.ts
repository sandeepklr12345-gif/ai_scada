import type { Resource } from '../api/client'
import type { SimState } from './client'
import { criticalEvents } from './criticalEvents'
import type { CriticalEvents } from './criticalEvents'

const preference = 'ai-scada-alarm-muted-v1'
const staleAfter = 3500 // state polls every second, with a three-second request timeout
type Playback = 'waiting' | 'ready' | 'blocked' | 'unsupported' | 'muted'
export type SoundStatus = { playback: Playback; ringing: boolean; stale: boolean; elsewhere: boolean }
export const initialSound: SoundStatus = { playback: 'waiting', ringing: false, stale: false, elsewhere: false }

function readMute() {
  try { return localStorage.getItem(preference) === '1' } catch { return false }
}

/** One per shell. Has no command client or credentials. */
export class AlarmAudio {
  private status = initialSound
  private context: AudioContext | null = null
  private events: CriticalEvents | null = null
  private received = -Infinity
  private watchdog = 0
  private interval = 0
  private voices = new Set<OscillatorNode>()
  private release?: () => void
  private session = 0
  private pending = false
  private notify: (status: SoundStatus) => void

  constructor(notify: (status: SoundStatus) => void) {
    this.notify = notify
  }

  private update(change: Partial<SoundStatus>) {
    this.status = { ...this.status, ...change }
    this.notify(this.status)
  }

  attach() {
    this.received = -Infinity
    this.update({ ...initialSound, playback: readMute() ? 'muted' : 'waiting' })
    const gesture = (e: MouseEvent | KeyboardEvent) => {
      if (this.status.playback !== 'waiting' || (e.target instanceof Element && e.target.closest('[data-sound-control]'))) return
      if (e instanceof KeyboardEvent && (e.repeat || e.ctrlKey || e.metaKey || e.altKey || ['Shift', 'Control', 'Meta', 'Alt', 'Escape'].includes(e.key))) return
      this.enable()
    }
    const visibility = () => { if (document.hidden) this.disconnect() }
    const blur = () => { if (!navigator.locks) this.silence() }
    const storage = (e: StorageEvent) => {
      if (e.key === preference) this.applyMute(e.newValue === '1')
    }
    document.addEventListener('click', gesture, true)
    document.addEventListener('keydown', gesture, true)
    document.addEventListener('visibilitychange', visibility)
    window.addEventListener('blur', blur)
    window.addEventListener('pagehide', this.disconnect)
    window.addEventListener('storage', storage)
    return () => {
      document.removeEventListener('click', gesture, true)
      document.removeEventListener('keydown', gesture, true)
      document.removeEventListener('visibilitychange', visibility)
      window.removeEventListener('blur', blur)
      window.removeEventListener('pagehide', this.disconnect)
      window.removeEventListener('storage', storage)
      this.disconnect()
      this.close()
    }
  }

  observe(sample: Resource<SimState>) {
    if (document.hidden || sample.status !== 'ok') return this.disconnect()
    const at = Number(sample.at)
    const age = Date.now() - at
    if (!Number.isFinite(age) || at < this.received) return
    if (age >= staleAfter) return this.disconnect()
    if (at - this.received >= staleAfter) this.disconnect()
    const next = criticalEvents(this.events, sample.data, this.context?.state === 'running' && this.status.playback === 'ready')
    if (!next) return this.disconnect()
    if (next === this.events) return // regressing simulator clock cannot extend monitoring
    if (this.status.elsewhere && [...next.ringing].some(id => !this.events?.ringing.has(id))) {
      this.update({ elsewhere: false })
    }
    this.events = next
    this.received = at
    window.clearTimeout(this.watchdog)
    this.watchdog = window.setTimeout(this.disconnect, staleAfter - age)
    if (this.status.stale) this.update({ stale: false })
    if (!next.ringing.size) this.stop()
    else if (!this.interval && !this.pending && !this.status.elsewhere) this.claim()
  }

  private disconnect = () => {
    window.clearTimeout(this.watchdog)
    this.events = null
    this.stop()
    if (!this.status.stale) this.update({ stale: true })
  }

  silence = () => {
    this.events?.ringing.clear()
    this.stop()
  }

  private applyMute(muted: boolean) {
    if (muted === (this.status.playback === 'muted')) return
    this.silence()
    this.close()
    this.update({ playback: muted ? 'muted' : 'waiting' })
  }

  toggle = () => {
    const muted = this.status.playback !== 'muted'
    this.applyMute(muted)
    try { localStorage.setItem(preference, muted ? '1' : '0') } catch { /* tab-local preference */ }
    if (!muted) this.enable()
  }

  enable = () => {
    if (document.hidden || this.status.playback === 'muted') return
    if (this.status.playback === 'blocked') this.close() // resume may be pending indefinitely
    if (this.context) return
    if (!window.AudioContext) return this.update({ playback: 'unsupported' })
    try {
      const context = this.context = new window.AudioContext()
      const check = () => {
        if (this.context !== context) return
        if (context.state === 'running') this.update({ playback: 'ready' })
        else this.blocked()
      }
      context.onstatechange = check
      if (context.state === 'running') check()
      else {
        this.update({ playback: 'blocked' })
        void context.resume().then(check, () => { if (this.context === context) this.blocked() })
      }
    } catch { this.blocked() }
  }

  private blocked() {
    this.silence()
    this.close()
    this.update({ playback: 'blocked' })
  }

  private close() {
    const context = this.context
    this.context = null
    if (!context) return
    context.onstatechange = null
    if (context.state !== 'closed') void context.close().catch(() => {})
  }

  // A visible tab holds an exclusive, same-origin lock only while sounding.
  // Never enqueue an old event behind another tab's cadence.
  private claim() {
    if (!navigator.locks) {
      if (document.hasFocus()) this.start()
      else this.silence()
      return
    }
    const session = ++this.session
    this.pending = true
    void navigator.locks.request('ai-scada-critical-audio', { ifAvailable: true }, lock => {
      if (session !== this.session) return
      this.pending = false
      if (!lock) return this.update({ elsewhere: true })
      const held = new Promise<void>(resolve => { this.release = resolve })
      this.start()
      return held
    }).catch(() => { if (session === this.session) this.blocked() })
  }

  private start() {
    this.interval = window.setInterval(this.pulse, 3000)
    this.update({ ringing: true })
    this.pulse()
  }

  private pulse = () => {
    const context = this.context
    if (document.hidden || Date.now() - this.received >= staleAfter) return this.disconnect()
    if (!context || context.state !== 'running') return this.blocked()
    try {
      const now = context.currentTime
      for (const [offset, frequency] of [[0, 660], [0.25, 520]]) {
        const tone = context.createOscillator()
        const gain = context.createGain()
        const start = now + offset
        tone.type = 'sine'
        tone.frequency.value = frequency
        gain.gain.setValueAtTime(0, start)
        gain.gain.linearRampToValueAtTime(0.04, start + 0.015)
        gain.gain.linearRampToValueAtTime(0, start + 0.17)
        tone.connect(gain)
        gain.connect(context.destination)
        this.voices.add(tone)
        tone.onended = () => {
          tone.disconnect()
          gain.disconnect()
          this.voices.delete(tone)
        }
        tone.start(start)
        tone.stop(start + 0.18)
      }
    } catch { this.blocked() }
  }

  private stop() {
    ++this.session
    this.pending = false
    window.clearInterval(this.interval)
    this.interval = 0
    this.release?.()
    this.release = undefined
    for (const tone of this.voices) {
      tone.disconnect()
      try { tone.stop() } catch { /* already ended */ }
    }
    this.voices.clear()
    if (this.status.ringing || this.status.elsewhere) this.update({ ringing: false, elsewhere: false })
  }
}
