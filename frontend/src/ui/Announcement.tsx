import type { ReactNode } from 'react'
import { describeError } from '@/api/errors'
import { Notice } from './Notice'

export type Message = { tone: 'info' | 'error'; title: string; detail?: ReactNode }

/** A failed action as a message; `title` says what failed when the error alone would not. */
// oxlint-disable-next-line react/only-export-components
export function errorMessage(error: unknown, title?: string): Message {
  const described = describeError(error)
  return { tone: 'error', title: title ?? described.title, detail: described.detail }
}

/**
 * Where the result of an action is shown. Both live regions stay mounted: screen readers
 * announce what changes inside one, not a region that appears with its text already there.
 */
export function Announcement({ message }: { message: Message | null }) {
  const notice = message && (
    <div className="mt-3">
      <Notice silent tone={message.tone} title={message.title}>
        {message.detail}
      </Notice>
    </div>
  )
  return (
    <>
      <div role="status">{message?.tone === 'info' && notice}</div>
      <div role="alert">{message?.tone === 'error' && notice}</div>
    </>
  )
}
