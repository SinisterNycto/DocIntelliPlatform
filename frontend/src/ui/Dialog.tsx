import { X } from 'lucide-react'
import { useEffect, useId, useRef, type ReactNode } from 'react'
import { Button } from './Button'

export type DialogProps = {
  /** Keep the Dialog mounted and toggle this, so focus returns to the opener. */
  open: boolean
  title: string
  onClose: () => void
  children: ReactNode
}

/** A modal on the native <dialog>: focus is trapped and Escape asks to close. */
export function Dialog({ open, title, onClose, children }: DialogProps) {
  const ref = useRef<HTMLDialogElement>(null)
  const titleId = useId()

  useEffect(() => {
    const dialog = ref.current
    if (!dialog) return
    if (open && !dialog.open) dialog.showModal()
    if (!open && dialog.open) dialog.close()
  }, [open])

  return (
    <dialog
      ref={ref}
      aria-labelledby={titleId}
      // Escape: the caller decides, through `open`. A file input inside also
      // fires `cancel`, which bubbles here and must not close the dialog.
      onCancel={(event) => {
        if (event.target !== event.currentTarget) return
        event.preventDefault()
        onClose()
      }}
      // Browsers may close despite preventDefault (a repeated Escape).
      onClose={(event) => {
        if (open && event.target === event.currentTarget && !event.currentTarget.open) onClose()
      }}
      className="m-auto max-h-[calc(100dvh-2rem)] w-[min(30rem,calc(100vw-2rem))] rounded-md border bg-white p-0 text-ink shadow-xl backdrop:bg-ink/40"
    >
      {open && (
        <div className="p-5">
          <div className="flex items-start justify-between gap-4">
            <h2 id={titleId} className="min-w-0 pt-1.5 text-lg leading-snug font-semibold wrap-anywhere">
              {title}
            </h2>
            <Button
              type="button"
              variant="quiet"
              aria-label="Close"
              onClick={onClose}
              className="-mt-0.5 -mr-2 w-10 shrink-0 px-0 text-muted pointer-coarse:w-11"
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
