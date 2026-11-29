// How a list that comes from the API looks while loading and when it can't be read.
import { describeError } from '@/api/errors'
import { Button } from './Button'
import { cn } from './cn'
import { Notice } from './Notice'
import { Skeleton } from './Skeleton'

export function LoadingRows({ label, className }: { label: string; className?: string }) {
  return (
    <div role="status" className={cn('card space-y-3 p-5', className)}>
      <span className="sr-only">{label}</span>
      {['w-1/3', 'w-2/3', 'mt-6 w-1/4', 'w-1/2'].map((size) => (
        <Skeleton key={size} className={cn(size)} />
      ))}
    </div>
  )
}

export function LoadFailure({
  error,
  retrying,
  onRetry,
}: {
  error: unknown
  retrying: boolean
  onRetry: () => void
}) {
  const { title, detail } = describeError(error)
  return (
    <Notice
      tone="error"
      title={title}
      action={
        <Button type="button" variant="secondary" busy={retrying} onClick={onRetry}>
          Try again
        </Button>
      }
    >
      {detail}
    </Notice>
  )
}

/** For a list that is shown but could not be refreshed. Keep it mounted. */
export function StaleNote({ stale }: { stale: boolean }) {
  return (
    <div role="status">
      {stale && (
        <p className="mb-2 text-[0.78rem] text-warn">
          Couldn't refresh. Showing what was last loaded.
        </p>
      )}
    </div>
  )
}
