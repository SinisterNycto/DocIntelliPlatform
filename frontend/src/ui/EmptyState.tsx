import type { ReactNode } from 'react'

export type EmptyStateProps = {
  title: ReactNode
  /** What to do next. */
  children: ReactNode
  action?: ReactNode
}

export function EmptyState({ title, children, action }: EmptyStateProps) {
  return (
    <div className="py-10">
      <h2 className="text-lg font-semibold">{title}</h2>
      <div className="mt-1 max-w-[65ch] text-muted">{children}</div>
      {action && <div className="mt-4">{action}</div>}
    </div>
  )
}
