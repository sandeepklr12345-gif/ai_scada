import { Component } from 'react'
import type { ErrorInfo, ReactNode } from 'react'
import { NotConnected } from '../design/components'

/** Keeps a drawing error in one view from blanking the page: the title block and the rail stay, and the view says it failed. */
export class ViewBoundary extends Component<{ children: ReactNode }, { message: string | null }> {
  state = { message: null as string | null }

  static getDerivedStateFromError(error: unknown) {
    return { message: error instanceof Error ? error.message : 'unknown error' }
  }

  componentDidCatch(error: unknown, info: ErrorInfo) {
    console.error('View failed to draw', error, info.componentStack)
  }

  render() {
    return this.state.message === null ? this.props.children : (
      <div className="vw-failed-view" role="alert">
        <NotConnected reason={`This view could not be drawn (${this.state.message}). Nothing is shown in its place.`} />
      </div>
    )
  }
}
