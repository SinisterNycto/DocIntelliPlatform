import { useEffect, useRef, type SyntheticEvent } from 'react'

/**
 * What a native modal <dialog> needs to follow `open`: spread the result on the element.
 * Focus is trapped by the browser and Escape asks to close.
 */
export function useModal(open: boolean, onClose: () => void) {
  const ref = useRef<HTMLDialogElement>(null)

  useEffect(() => {
    const dialog = ref.current
    if (!dialog) return
    if (open && !dialog.open) dialog.showModal()
    if (!open && dialog.open) dialog.close()
  }, [open])

  return {
    ref,
    // Escape: the caller decides, through `open`. A file input or a dialog inside also
    // fires `cancel`, which bubbles here and must not close this one.
    onCancel: (event: SyntheticEvent<HTMLDialogElement>) => {
      if (event.target !== event.currentTarget) return
      event.preventDefault()
      onClose()
    },
    // Browsers may close despite preventDefault (a repeated Escape).
    onClose: (event: SyntheticEvent<HTMLDialogElement>) => {
      if (open && event.target === event.currentTarget && !event.currentTarget.open) onClose()
    },
  }
}
