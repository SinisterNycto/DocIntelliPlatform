import type { ReactNode } from 'react'
import { Announcement, errorMessage } from './Announcement'
import { Button } from './Button'
import { Dialog } from './Dialog'

export type ConfirmDialogProps = {
  open: boolean
  title: string
  confirmLabel: string
  busy: boolean
  /** Why the last try failed, or null. */
  error: unknown
  onConfirm: () => void
  onClose: () => void
  /** What will be lost. */
  children: ReactNode
}

/** "Are you sure?" for a destructive action. Keep it mounted and toggle `open`. */
export function ConfirmDialog({
  open,
  title,
  confirmLabel,
  busy,
  error,
  onConfirm,
  onClose,
  children,
}: ConfirmDialogProps) {
  return (
    <Dialog open={open} title={title} onClose={onClose}>
      <div className="wrap-anywhere">{children}</div>
      <Announcement message={error ? errorMessage(error) : null} />
      <div className="mt-5 flex flex-wrap justify-end gap-2">
        <Button type="button" variant="secondary" onClick={onClose}>
          Cancel
        </Button>
        <Button type="button" variant="danger" busy={busy} onClick={onConfirm}>
          {confirmLabel}
        </Button>
      </div>
    </Dialog>
  )
}
