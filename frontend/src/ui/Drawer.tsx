import { useEffect, useRef, type ReactNode } from 'react'
import { cn } from './cn'
import { useModal } from './useModal'

export type DrawerProps = {
  open: boolean
  /** The edge it comes from. */
  side: 'left' | 'bottom'
  /** Its accessible name. */
  label: string
  onClose: () => void
  /** A selector for what takes focus on opening; else the browser's choice. */
  initialFocus?: string
  /** Where focus goes once closed. A click does not focus a button in every browser. */
  returnFocus?: () => HTMLElement | null
  children: ReactNode
}

const sides = {
  left: 'drawer-left inset-y-0 left-0 h-dvh max-h-none w-[min(19rem,calc(100vw-3rem))] border-r',
  bottom:
    'drawer-bottom inset-x-0 bottom-0 mt-auto max-h-[85dvh] w-full rounded-t-lg border-t shadow-xl',
}

/** A modal on one edge of a small screen. A tap outside closes it. */
export function Drawer({
  open,
  side,
  label,
  onClose,
  initialFocus,
  returnFocus,
  children,
}: DrawerProps) {
  const modal = useModal(open, onClose)
  const dialog = modal.ref
  const wasOpen = useRef(false)
  // Read when `open` changes, which the callbacks themselves must not trigger.
  const focus = useRef({ initialFocus, returnFocus })
  useEffect(() => {
    focus.current = { initialFocus, returnFocus }
  })

  // After useModal's effect, so the dialog has been opened or closed by now.
  useEffect(() => {
    const { initialFocus, returnFocus } = focus.current
    if (open && initialFocus) dialog.current?.querySelector<HTMLElement>(initialFocus)?.focus()
    if (!open && wasOpen.current) returnFocus?.()?.focus()
    wasOpen.current = open
  }, [open, dialog])

  return (
    <dialog
      {...modal}
      aria-label={label}
      // The content fills the dialog, so a click on the dialog itself is on the backdrop.
      onClick={(event) => event.target === event.currentTarget && onClose()}
      className={cn(
        'fixed m-0 max-w-none overflow-hidden bg-tint p-0 text-ink open:flex open:flex-col backdrop:bg-ink/40',
        sides[side],
      )}
    >
      {open && children}
    </dialog>
  )
}
