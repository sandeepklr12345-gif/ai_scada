import { StrictMode } from 'react'
import { createRoot } from 'react-dom/client'
import './index.css'
import App from './App.tsx'
import { applyTheme, initialTheme } from './design/theme'

const root = createRoot(document.getElementById('root')!)

// The design gallery (#/design) and the overview prototype (#/design/overview) exist only in development builds,
// so their placeholder values cannot ship.
if (import.meta.env.DEV && window.location.hash.startsWith('#/design')) {
  applyTheme(initialTheme())
  window.addEventListener('hashchange', () => window.location.reload())
  const page = window.location.hash.startsWith('#/design/overview') ? import('./design/Overview') : import('./design/Gallery')
  void page.then(({ default: Page }) => {
    root.render(<StrictMode><Page /></StrictMode>)
  })
} else {
  root.render(<StrictMode><App /></StrictMode>)
}
