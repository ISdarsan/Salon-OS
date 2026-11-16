import { RouterProvider } from 'react-router-dom'
import { ErrorBoundary } from '@/components/feedback/ErrorBoundary'
import { AuthProvider } from '@/features/auth/AuthProvider'
import type { AuthClient } from '@/features/auth/authClient'
import { router } from '@/routes'

export default function App({ authClient }: { authClient: AuthClient | null }) {
  return (
    <ErrorBoundary>
      <AuthProvider client={authClient}>
        <RouterProvider router={router} />
      </AuthProvider>
    </ErrorBoundary>
  )
}
