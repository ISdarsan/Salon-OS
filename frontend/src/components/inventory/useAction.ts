import { useState } from 'react'

/** Runs one async action and tracks busy / failure / done, so every form reports honestly. */
export function useAction() {
  const [state, setState] = useState<{ busy: boolean; failure: unknown; done: boolean }>({
    busy: false,
    failure: null,
    done: false,
  })
  const run = async (work: () => Promise<unknown>): Promise<boolean> => {
    setState({ busy: true, failure: null, done: false })
    try {
      await work()
      setState({ busy: false, failure: null, done: true })
      return true
    } catch (error) {
      setState({ busy: false, failure: error, done: false })
      return false
    }
  }
  return { ...state, run, reset: () => setState({ busy: false, failure: null, done: false }) }
}
