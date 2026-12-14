import { useEffect, useState } from 'react'

const key = 'ai-scada-expanded-plant-v1'
const isFull = () => document.fullscreenElement === document.documentElement

export function PlantTools({ overview }: { overview: boolean }) {
  const [expanded, setExpanded] = useState(() => {
    try { return overview && localStorage.getItem(key) === 'true' } catch { return false }
  })
  const [full, setFull] = useState(isFull)
  const [error, setError] = useState('')

  function expand(next: boolean) {
    setExpanded(next)
    try { localStorage.setItem(key, String(next)) } catch { /* session only */ }
  }
  useEffect(() => {
    const sync = () => { setFull(isFull()); setError('') }
    document.addEventListener('fullscreenchange', sync)
    return () => document.removeEventListener('fullscreenchange', sync)
  }, [])
  useEffect(() => {
    if (!expanded || full) return
    function escape(event: KeyboardEvent) {
      if (event.key === 'Escape' && !event.defaultPrevented &&
          !document.querySelector('[role="dialog"], [aria-modal="true"], .app-menu[aria-expanded="true"]:focus, .app-pages:focus-within')) expand(false)
    }
    document.addEventListener('keydown', escape)
    return () => document.removeEventListener('keydown', escape)
  }, [expanded, full])

  async function toggleScreen() {
    setError('')
    try {
      // Fullscreen the whole application to retain alarm status and emergency access.
      if (isFull()) await document.exitFullscreen()
      else await document.documentElement.requestFullscreen()
    } catch {
      setError(isFull() ? 'Could not exit fullscreen. Press Escape.' : 'Fullscreen is blocked in this browser.')
    }
  }
  return <>
    {overview && !full && <button type="button" className="dx-btn" data-expand="" aria-pressed={expanded}
      onClick={() => expand(!expanded)}>{expanded ? 'Restore layout' : 'Expand plant'}</button>}
    {(document.fullscreenEnabled || full) && <button type="button" className="dx-btn"
      onClick={toggleScreen}>{full ? 'Exit fullscreen' : 'Enter fullscreen'}</button>}
    {error && <span role="status" className="dx-small">{error}</span>}
  </>
}
