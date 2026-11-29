import type { ReactNode } from 'react'
import { cn } from './cn'

export type EmptyStateProps = {
  title: ReactNode
  /** What to do next. */
  children: ReactNode
  action?: ReactNode
  className?: string
}

export function EmptyState({ title, children, action, className }: EmptyStateProps) {
  return (
    <div
      className={cn(
        'rounded-2xl border-2 border-dashed border-stack px-6 py-8 text-center',
        className,
      )}
    >
      <h2 className="text-base font-extrabold">{title}</h2>
      <div className="mx-auto mt-1 max-w-[52ch] text-muted">{children}</div>
      {action && <div className="mt-4">{action}</div>}
    </div>
  )
}
