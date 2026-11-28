import { useSyncExternalStore } from 'react'

/** Phone: below 768 px. Medium: up to 1280 px. Wide: from there. */
export type Layout = 'phone' | 'medium' | 'wide'

// In rem, as Tailwind's `md` and `xl` are, so scripts and styles change together.
const MEDIUM = '(min-width: 48rem)'
const WIDE = '(min-width: 80rem)'

// Without matchMedia (jsdom) the page is the wide one.
const supported = () => typeof window.matchMedia === 'function'

function read(): Layout {
  if (!supported() || window.matchMedia(WIDE).matches) return 'wide'
  return window.matchMedia(MEDIUM).matches ? 'medium' : 'phone'
}

function subscribe(onChange: () => void) {
  if (!supported()) return () => {}
  const lists = [MEDIUM, WIDE].map((query) => window.matchMedia(query))
  lists.forEach((list) => list.addEventListener('change', onChange))
  return () => lists.forEach((list) => list.removeEventListener('change', onChange))
}

export const useLayout = () => useSyncExternalStore(subscribe, read)
