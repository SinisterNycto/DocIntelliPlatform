import { cn } from './cn'

/** A placeholder for content that is loading; size it with className. */
export function Skeleton({ className }: { className?: string }) {
  return <div aria-hidden="true" className={cn('h-3.5 animate-pulse rounded bg-line/70', className)} />
}
