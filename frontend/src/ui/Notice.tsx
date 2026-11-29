import { CircleX, Info, TriangleAlert } from 'lucide-react'
import type { ReactNode } from 'react'
import { cn } from './cn'

// Opaque, so a notice reads the same on white, on the pale ground and on the blue rail.
const tones = {
  info: { role: 'status', Icon: Info, box: 'border-stack bg-chip', icon: 'text-blue' },
  warn: {
    role: 'status',
    Icon: TriangleAlert,
    box: 'border-warn/40 bg-warn-wash',
    icon: 'text-warn',
  },
  error: {
    role: 'alert',
    Icon: CircleX,
    box: 'border-danger/40 bg-danger-wash',
    icon: 'text-danger',
  },
}

export type NoticeProps = {
  tone: keyof typeof tones
  title: ReactNode
  children?: ReactNode
  action?: ReactNode
  /** No live role of its own: for a Notice inside a region that is already live. */
  silent?: boolean
}

export function Notice({ tone, title, children, action, silent = false }: NoticeProps) {
  const { role, Icon, box, icon } = tones[tone]
  return (
    <div
      role={silent ? undefined : role}
      // `on-white`: a blue focus ring even on the blue rail.
      className={cn('on-white flex items-start gap-3 rounded-xl border px-4 py-3 text-ink', box)}
    >
      <Icon aria-hidden="true" className={cn('mt-0.5 size-5 shrink-0', icon)} />
      <div className="min-w-0 flex-1 wrap-break-word">
        <p className="font-bold">{title}</p>
        {children && <div className="mt-0.5">{children}</div>}
        {action && <div className="mt-2">{action}</div>}
      </div>
    </div>
  )
}
