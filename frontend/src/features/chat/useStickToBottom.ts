import { useCallback, useLayoutEffect, useRef } from 'react'

// How close to the end still counts as being at the end.
const SLACK_PX = 40

/** Keeps a scroll box at its end as content arrives, until the reader scrolls away. */
export function useStickToBottom(resetKey: unknown) {
  const ref = useRef<HTMLDivElement>(null)
  const pinned = useRef(true)

  useLayoutEffect(() => {
    pinned.current = true
  }, [resetKey])

  useLayoutEffect(() => {
    const box = ref.current
    if (box && pinned.current) box.scrollTop = box.scrollHeight
  })

  const onScroll = useCallback(() => {
    const box = ref.current
    if (box) pinned.current = box.scrollHeight - box.scrollTop - box.clientHeight < SLACK_PX
  }, [])

  const pin = useCallback((to: boolean) => {
    pinned.current = to
  }, [])

  return { ref, onScroll, pin }
}
