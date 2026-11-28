import { useEffect, useRef, useState, type RefObject } from 'react'

type Options<T> = {
  remove: (item: T) => Promise<unknown>
  onDeleted: (item: T) => void
  /** The delete failed after the dialog was closed, so the page has to say so. */
  onLateError: (item: T, error: unknown) => void
  /** Focused after a delete: the button that opened the dialog is gone or disabled. */
  returnFocus: RefObject<HTMLElement | null>
}

/** The state behind a ConfirmDialog. Closing is always honoured, even while deleting. */
export function useConfirmDelete<T>({ remove, onDeleted, onLateError, returnFocus }: Options<T>) {
  const [target, setTarget] = useState<T | null>(null)
  const [pending, setPending] = useState<T | null>(null)
  const [error, setError] = useState<unknown>(null)
  const [deleted, setDeleted] = useState(0)
  const shown = useRef<T | null>(null)

  const show = (item: T | null) => {
    shown.current = item
    setTarget(item)
    setError(null)
  }

  // The dialog is a child, so it has closed by the time this runs.
  useEffect(() => {
    if (deleted) returnFocus.current?.focus()
  }, [deleted, returnFocus])

  const confirm = async () => {
    if (target === null) return
    const item = target
    setPending(item)
    setError(null)
    try {
      await remove(item)
    } catch (failure) {
      if (shown.current === item) setError(failure)
      else onLateError(item, failure)
      return
    } finally {
      setPending((current) => (current === item ? null : current))
    }
    if (shown.current === item) show(null)
    setDeleted((count) => count + 1)
    onDeleted(item)
  }

  return {
    target,
    error,
    busy: target !== null && pending === target,
    ask: (item: T) => show(item),
    close: () => show(null),
    confirm,
  }
}
