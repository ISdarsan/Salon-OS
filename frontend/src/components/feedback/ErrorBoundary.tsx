import { Component, type ErrorInfo, type ReactNode } from 'react'
import { ErrorScreen } from './ErrorScreen'

interface ErrorBoundaryState {
  hasError: boolean
}

/** Last line of defence: a rendering crash shows a recoverable screen instead of a blank page. */
export class ErrorBoundary extends Component<{ children: ReactNode }, ErrorBoundaryState> {
  override state: ErrorBoundaryState = { hasError: false }

  static getDerivedStateFromError(): ErrorBoundaryState {
    return { hasError: true }
  }

  override componentDidCatch(error: Error, info: ErrorInfo): void {
    // Details go to the console only; nothing sensitive is rendered. Hook up error tracking here later.
    console.error('Unhandled UI error', error, info.componentStack)
  }

  override render(): ReactNode {
    if (this.state.hasError) {
      return <ErrorScreen onRetry={() => this.setState({ hasError: false })} />
    }
    return this.props.children
  }
}
