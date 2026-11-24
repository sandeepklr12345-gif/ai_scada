export type Theme = 'dark' | 'light'

const KEY = 'ai-scada-theme'

function isTheme(value: unknown): value is Theme {
  return value === 'dark' || value === 'light'
}

/** The remembered theme, else the system preference, else dark. Storage may be blocked, so every access is guarded. */
export function initialTheme(): Theme {
  try {
    const stored = window.localStorage.getItem(KEY)
    if (isTheme(stored)) return stored
  } catch {
    /* storage unavailable: fall through */
  }
  return window.matchMedia?.('(prefers-color-scheme: light)').matches ? 'light' : 'dark'
}

export function applyTheme(theme: Theme): void {
  document.documentElement.dataset.theme = theme
  try {
    window.localStorage.setItem(KEY, theme)
  } catch {
    /* the page works without the remembered choice */
  }
}
