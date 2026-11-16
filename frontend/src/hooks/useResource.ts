import { useCallback, useEffect, useRef, useState } from 'react'

export interface ResourceState<T> {
  data: T | null
  error: unknown
  loading: boolean
  reload: () => void
}

/**
 * Load data when `deps` change (and on demand via reload). Stale responses from superseded requests are
 * ignored, and the request is aborted when the component unmounts.
 */
export function useResource<T>(
  fetcher: (signal: AbortSignal) => Promise<T>,
  deps: readonly unknown[],
  enabled = true,
): ResourceState<T> {
  const [state, setState] = useState<{ data: T | null; error: unknown; key: string }>({
    data: null,
    error: null,
    key: '',
  })
  const [version, setVersion] = useState(0)
  const fetcherRef = useRef(fetcher)
  // Keep the latest fetcher without re-running the request effect; declared first so it runs first.
  useEffect(() => {
    fetcherRef.current = fetcher
  })

  const key = JSON.stringify([...deps, version, enabled])
  useEffect(() => {
    if (!enabled) return
    const controller = new AbortController()
    fetcherRef
      .current(controller.signal)
      .then((data) => setState({ data, error: null, key }))
      .catch((error: unknown) => {
        if (!controller.signal.aborted) setState({ data: null, error, key })
      })
    return () => controller.abort()
  }, [key, enabled])

  const reload = useCallback(() => setVersion((v) => v + 1), [])
  const loading = enabled && state.key !== key
  return { data: state.key === key ? state.data : null, error: state.key === key ? state.error : null, loading, reload }
}
