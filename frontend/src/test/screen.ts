// jsdom has no matchMedia. This answers the width queries the layout asks, and can resize.
import { act } from '@testing-library/react'
import { vi } from 'vitest'

export function screenWidth(initial: number) {
  let width = initial
  const listeners = new Set<() => void>()
  vi.stubGlobal('matchMedia', (query: string) => ({
    media: query,
    get matches() {
      return width >= Number(/min-width:\s*([\d.]+)rem/.exec(query)?.[1]) * 16
    },
    addEventListener: (_: string, listener: () => void) => listeners.add(listener),
    removeEventListener: (_: string, listener: () => void) => listeners.delete(listener),
  }))
  return {
    resize(next: number) {
      width = next
      act(() => listeners.forEach((listener) => listener()))
    },
  }
}
