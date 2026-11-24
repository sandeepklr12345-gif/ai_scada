import { StrictMode } from 'react'
import { createRoot } from 'react-dom/client'
import './index.css'
import App from './App.tsx'
import { applyTheme, initialTheme } from './design/theme'

const root = createRoot(document.getElementById('root')!)

// The theme is set before the first paint, so there is no flash of the other one.
applyTheme(initialTheme())

// The design gallery (#/design) exists only in development builds, so its placeholder values cannot ship.
if (import.meta.env.DEV && window.location.hash.startsWith('#/design')) {
  window.addEventListener('hashchange', () => window.location.reload())
  void import('./design/Gallery').then(({ default: Page }) => {
    root.render(<StrictMode><Page /></StrictMode>)
  })
} else {
  root.render(<StrictMode><App /></StrictMode>)
}
