// The hosted backend sleeps when nobody uses it and takes up to a minute to start. Until it
// answers, the signed-in app is not shown: its first requests would only fail.
import { LoaderCircle, TriangleAlert } from 'lucide-react'
import { useEffect, useState, type ReactNode } from 'react'
import { Link } from 'react-router-dom'
import { useHealth } from '@/api/queries'
import { Button } from '@/ui/Button'
import { Standalone } from '@/ui/Standalone'

/** How often to ask again while the backend is asleep. */
export const RETRY_MS = 5000
/** How long to wait before saying it is offline. */
export const GIVE_UP_MS = 180_000
// A first answer slower than this shows the waking text; a quick one shows nothing.
const QUIET_MS = 1000

// The headline of a plain page, as on Not found.
const heading = 'mt-3 text-[1.625rem] leading-[1.15] font-extrabold tracking-[-0.025em] text-balance'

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
        <div role="status">
          <TriangleAlert aria-hidden="true" className="size-6 text-warn" />
          <h1 className={heading}>The live demo is offline right now.</h1>
        </div>
        <div className="mt-5 flex flex-wrap items-center gap-x-5 gap-y-3">
          <Button
            type="button"
            onClick={() => {
              setOffline(false)
              setRound((r) => r + 1)
              void health.refetch()
            }}
          >
            Try again
          </Button>
          <Link
            to="/"
            className="font-bold text-blue underline underline-offset-2 pointer-coarse:inline-flex pointer-coarse:min-h-11 pointer-coarse:items-center"
          >
            Back to the home page
          </Link>
        </div>
      </Standalone>
    )
  }

  if (slow || health.isError) {
    return (
      <Standalone>
        <div role="status">
          {/* Turns while it waits; with reduced motion it stands still. */}
          <LoaderCircle aria-hidden="true" className="size-6 animate-spin text-blue" />
          <h1 className={heading}>Waking up the live demo, this can take a minute.</h1>
        </div>
      </Standalone>
    )
  }

  return null
}
