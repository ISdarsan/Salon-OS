import { useState } from 'react'

/** The latest non-null value, so a sheet stays on screen (and keeps what was typed) while its data reloads. */
export function useKept<T>(data: T | null): T | null {
  const [kept, setKept] = useState<T | null>(data)
  // derived state: adjusting it while rendering (React's documented pattern) avoids an extra effect and render
  if (data !== null && data !== kept) setKept(data)
  return data ?? kept
}
