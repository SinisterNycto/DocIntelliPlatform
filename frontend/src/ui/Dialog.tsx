import { X } from 'lucide-react'
import { useEffect, useId, type ReactNode } from 'react'
import { Button } from './Button'
import { useModal } from './useModal'

export type DialogProps = {
  /** Keep the Dialog mounted and toggle this, so focus returns to the opener. */
  open: boolean
  title: string
  onClose: () => void
  /** A selector for what takes focus on opening; else the browser's choice. */
  initialFocus?: string
  children: ReactNode
}

/** A modal on the native <dialog>: focus is trapped and Escape asks to close. */
export function Dialog({ open, title, onClose, initialFocus, children }: DialogProps) {
  const modal = useModal(open, onClose)
  const dialog = modal.ref
  const titleId = useId()

  // After useModal's effect, so the dialog is open by now.
  useEffect(() => {
    if (open && initialFocus) dialog.current?.querySelector<HTMLElement>(initialFocus)?.focus()
  }, [open, initialFocus, dialog])

  return (
    <dialog
      {...modal}
      aria-labelledby={titleId}
      className="m-auto max-h-[calc(100dvh-2rem)] w-[min(28rem,calc(100vw-2rem))] rounded-2xl bg-white p-0 text-left text-ink shadow-page backdrop:bg-ink/50"
    >
      {open && (
        <div className="p-5 sm:p-6">
          <div className="flex items-start justify-between gap-4">
            <h2
              id={titleId}
              className="min-w-0 pt-2 text-base leading-snug font-extrabold wrap-anywhere"
            >
              {title}
            </h2>
            <Button
              type="button"
              variant="quiet"
              aria-label="Close"
              onClick={onClose}
              className="-mr-2 w-10 shrink-0 px-0 text-muted pointer-coarse:w-11"
            >
              <X aria-hidden="true" className="size-5" />
            </Button>
          </div>
          <div className="mt-3">{children}</div>
        </div>
      )}
    </dialog>
  )
}
