import { StrictMode } from 'react'
import { createRoot } from 'react-dom/client'
import App from './App'
import { createSupabaseAuthClient } from './features/auth/supabaseAuthClient'
import './i18n'
import './index.css'

const container = document.getElementById('root')
if (!container) throw new Error('Root element #root not found')

// null when Supabase is not configured: the app then shows a clear configuration message.
const authClient = createSupabaseAuthClient()

createRoot(container).render(
  <StrictMode>
    <App authClient={authClient} />
  </StrictMode>,
)
