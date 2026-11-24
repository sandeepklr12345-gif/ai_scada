import { StrictMode } from 'react'
import { createRoot } from 'react-dom/client'
import './index.css'
import App from './App.tsx'
import { applyTheme, initialTheme } from './design/theme'

const root = createRoot(document.getElementById('root')!)

// The design-system gallery (#/design) exists only in development builds, so its placeholder values cannot ship.
if (import.meta.env.DEV && window.location.hash.startsWith('#/design')) {
  applyTheme(initialTheme())
  void import('./design/Gallery').then(({ default: Gallery }) => {
    root.render(<StrictMode><Gallery /></StrictMode>)
  })
} else {
  root.render(<StrictMode><App /></StrictMode>)
}
