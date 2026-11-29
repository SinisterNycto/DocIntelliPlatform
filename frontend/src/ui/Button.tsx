import { LoaderCircle } from 'lucide-react'
import type { ComponentPropsWithRef } from 'react'
import { cn } from './cn'

const variants = {
  primary: 'bg-blue text-white enabled:hover:brightness-90 enabled:active:brightness-75',
  secondary: 'border-line bg-white text-ink enabled:hover:bg-page enabled:active:bg-faint',
  quiet: 'text-blue enabled:hover:bg-ink/5 enabled:active:bg-ink/10',
  danger: 'bg-danger text-white enabled:hover:brightness-90 enabled:active:brightness-75',
}

/** The shape of a button, for a link that is drawn as one too. */
// oxlint-disable-next-line react/only-export-components
export const buttonShape =
  'relative inline-flex min-h-10 items-center justify-center gap-2 rounded-[10px] border border-transparent px-4 py-1.5 font-bold whitespace-nowrap transition-[background-color,filter] duration-150 pointer-coarse:min-h-11'

export type ButtonProps = ComponentPropsWithRef<'button'> & {
  variant?: keyof typeof variants
  busy?: boolean
}

export function Button({
  variant = 'primary',
  busy = false,
  disabled,
  className,
  children,
  onClick,
  ...props
}: ButtonProps) {
  return (
    <button
      {...props}
      // Busy is not `disabled`, which would drop focus. The press is refused instead, which
      // also stops a form from being sent again.
      disabled={disabled && !busy}
      aria-disabled={busy || undefined}
      aria-busy={busy || undefined}
      onClick={busy ? (event) => event.preventDefault() : onClick}
      className={cn(
        buttonShape,
        variants[variant],
        busy ? 'cursor-progress' : 'disabled:cursor-not-allowed disabled:opacity-50',
        className,
      )}
    >
      {/* The label stays in place while busy, so the button keeps its size and name. */}
      <span className={cn('inline-flex items-center gap-2', busy && 'opacity-0')}>{children}</span>
      {busy && <LoaderCircle aria-hidden="true" className="absolute size-4 animate-spin" />}
    </button>
  )
}
