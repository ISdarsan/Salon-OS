/// <reference types="vite/client" />

interface ImportMetaEnv {
  /** Base URL of the SalonOS backend API, e.g. http://localhost:8000 */
  readonly VITE_API_BASE_URL?: string
  /** Supabase project URL (public). Used from Phase 2B (auth). */
  readonly VITE_SUPABASE_URL?: string
  /** Supabase publishable (anon) key — safe for browsers. NEVER put a secret key here. */
  readonly VITE_SUPABASE_PUBLISHABLE_KEY?: string
}

interface ImportMeta {
  readonly env: ImportMetaEnv
}
