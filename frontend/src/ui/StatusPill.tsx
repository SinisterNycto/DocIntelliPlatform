import { cn } from './cn'

const tones = {
  ok: 'bg-ok-wash text-ok',
  busy: 'bg-busy-wash text-busy',
  failed: 'bg-danger-wash text-danger',
  idle: 'bg-faint text-muted',
}

export type Tone = keyof typeof tones

/** A state in one word, coloured as well. */
export function StatusPill({ tone, children }: { tone: Tone; children: string }) {
  return (
    <span
      className={cn(
        'inline-flex items-center gap-1.5 rounded-full px-2.5 py-0.5 text-xs font-bold',
        tones[tone],
      )}
    >
      <span aria-hidden="true" className="size-1.5 shrink-0 rounded-full bg-current" />
      {children}
    </span>
  )
}

export function ProgressBar({
  label,
  done,
  total,
}: {
  label: string
  done: number
  total: number
}) {
  return (
    <div
      role="progressbar"
      aria-label={label}
      aria-valuemin={0}
      aria-valuenow={done}
      aria-valuemax={total}
      className="mt-1.5 h-1.5 w-full max-w-32 overflow-hidden rounded-full bg-faint"
    >
      <div
        className="h-full rounded-full bg-blue transition-[width] duration-300"
        style={{ width: `${Math.min(100, (done / total) * 100)}%` }}
      />
    </div>
  )
}
