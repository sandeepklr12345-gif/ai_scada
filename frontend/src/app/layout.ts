const KEY = 'ai-scada-layout-v1'
type Layout = { mode: 'Explorer' | 'Operator'; collapsed: boolean }

// Display preferences only. A saved mode must never supply a role or credentials.
export function readLayout(): Layout {
  try {
    const value = JSON.parse(localStorage.getItem(KEY) ?? 'null')
    return { mode: value?.mode === 'Operator' ? 'Operator' : 'Explorer', collapsed: value?.collapsed === true }
  } catch {
    return { mode: 'Explorer', collapsed: false }
  }
}

export function saveLayout({ mode, collapsed }: Layout) {
  try {
    localStorage.setItem(KEY, JSON.stringify({ mode, collapsed }))
  } catch {
    // The current window can still use its in-memory settings.
  }
}
