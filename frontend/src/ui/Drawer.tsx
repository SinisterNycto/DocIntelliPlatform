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
  // The side rail, so it is the rail's blue.
  left: 'drawer-left inset-y-0 left-0 h-dvh max-h-none w-[min(17rem,calc(100vw-3rem))] bg-blue text-white',
  bottom:
    'drawer-bottom inset-x-0 bottom-0 mt-auto max-h-[85dvh] w-full rounded-t-2xl bg-white text-ink shadow-page',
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
        'fixed m-0 max-w-none overflow-hidden p-0 open:flex open:flex-col backdrop:bg-ink/50',
        sides[side],
      )}
    >
      {open && children}
    </dialog>
  )
}
