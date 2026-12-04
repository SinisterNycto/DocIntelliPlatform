// The hosted backend sleeps when nobody uses it and takes up to a minute to start. Until it
// answers, the signed-in app is not shown: its first requests would only fail.
import { useEffect, useState, type ReactNode } from 'react'
import { Link } from 'react-router-dom'
import { useHealth } from '@/api/queries'
import { Button } from '@/ui/Button'
import { Notice } from '@/ui/Notice'
import { Standalone } from '@/ui/Standalone'

/** How often to ask again while the backend is asleep. */
export const RETRY_MS = 5000
/** How long to wait before saying it is offline. */
export const GIVE_UP_MS = 180_000
// A first answer slower than this shows the waking text; a quick one shows nothing.
const QUIET_MS = 1000

export function BackendGate({ children }: { children: ReactNode }) {
  // A new wait starts with each round: on mount, and on Try again.
  const [round, setRound] = useState(0)
  const [slow, setSlow] = useState(false)
  const [offline, setOffline] = useState(false)
  const health = useHealth(offline ? false : RETRY_MS)
  const awake = health.data !== undefined

  useEffect(() => {
    if (awake) return
    const quiet = setTimeout(() => setSlow(true), QUIET_MS)
    const giveUp = setTimeout(() => setOffline(true), GIVE_UP_MS)
    return () => {
      clearTimeout(quiet)
      clearTimeout(giveUp)
    }
  }, [awake, round])

  if (awake) return children

  if (offline) {
    return (
      <Standalone>
        <Notice
          tone="warn"
          title="The live demo is offline right now."
          action={
            <div className="flex flex-wrap items-center gap-x-4 gap-y-2">
              <Button
                variant="secondary"
                onClick={() => {
                  setOffline(false)
                  setRound((r) => r + 1)
                  void health.refetch()
                }}
              >
                Try again
              </Button>
              <Link to="/" className="font-bold text-blue underline">
                Back to the home page
              </Link>
            </div>
          }
        />
      </Standalone>
    )
  }

  if (slow || health.isError) {
    return (
      <Standalone>
        <Notice tone="info" title="Waking up the live demo, this can take a minute." />
      </Standalone>
    )
  }

  return null
}
