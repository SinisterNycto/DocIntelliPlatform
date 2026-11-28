// The answer stream of `POST /api/threads/{id}/messages`. EventSource can neither POST nor
// send a token, so the server-sent events are read from a fetch body.

import type { Schema } from './client'
import { toApiError } from './errors'
import { API_URL } from './url'

export type StreamEvent =
  | { type: 'retrieval'; data: Schema['RetrievalEvent'] }
  | { type: 'token'; data: Schema['TokenEvent'] }
  | { type: 'citations'; data: Schema['CitationsEvent'] }
  | { type: 'done'; data: Schema['DoneEvent'] }
  | { type: 'error'; data: Schema['ErrorEvent'] }

const EVENT_NAMES = new Set<string>(['retrieval', 'token', 'citations', 'done', 'error'])

// A "\r" at the very end may be the first half of a "\r\n" that the next chunk completes.
const LINE_END = /\r\n|\n|\r(?!$)/

/** The events in a `text/event-stream` body. Comments (keep-alive pings), unknown events and a
 *  trailing partial event are dropped. A read error, or data that is not JSON, is thrown. */
export async function* readSse(body: ReadableStream<Uint8Array>): AsyncGenerator<StreamEvent> {
  const reader = body.getReader()
  const decoder = new TextDecoder() // holds back a character split across chunks
  let buffer = ''
  let name = ''
  let data: string[] = []
  try {
    for (;;) {
      const { done, value } = await reader.read()
      if (done) return
      buffer += decoder.decode(value, { stream: true })
      const lines = buffer.split(LINE_END)
      buffer = lines.pop() ?? ''
      for (const line of lines) {
        if (line === '') {
          // A blank line ends the event.
          if (EVENT_NAMES.has(name) && data.length > 0) {
            yield { type: name, data: JSON.parse(data.join('\n')) } as StreamEvent
          }
          name = ''
          data = []
          continue
        }
        // `field: value`. A comment starts with ":", so its field name is empty.
        const colon = line.indexOf(':')
        const field = colon < 0 ? line : line.slice(0, colon)
        const text = colon < 0 ? '' : line.slice(colon + 1).replace(/^ /, '')
        if (field === 'event') name = text
        else if (field === 'data') data.push(text)
      }
    }
  } finally {
    // Closes the connection when the caller stops early. Rejects after a read error.
    void reader.cancel().catch(() => {})
  }
}

/** Asks `content` in a thread and yields the answer's events.
 *
 *  Throws when no answer was started: an ApiError for a non-2xx response, fetch's TypeError
 *  when there was no response. Once the answer is streaming, a dropped connection or an
 *  unreadable event just ends the events, so call `endOfStream` after the loop. Aborting
 *  `signal` always throws its reason (an AbortError), and nothing is yielded afterwards. */
export async function* streamAnswer(o: {
  token: string | null
  threadId: string
  content: string
  signal: AbortSignal
  baseUrl?: string
  /** Called once the server has taken the question (an OK response), before any event. */
  onOpen?: () => void
}): AsyncGenerator<StreamEvent> {
  const headers: Record<string, string> = { 'Content-Type': 'application/json' }
  if (o.token) headers.Authorization = `Bearer ${o.token}`
  const url = `${o.baseUrl ?? API_URL}/api/threads/${encodeURIComponent(o.threadId)}/messages`
  const response = await fetch(url, {
    method: 'POST',
    headers,
    body: JSON.stringify({ content: o.content }),
    signal: o.signal,
  })
  if (!response.ok) {
    const body: unknown = await response.json().catch(() => null)
    o.signal.throwIfAborted()
    throw toApiError(response, body)
  }
  o.signal.throwIfAborted()
  o.onOpen?.()
  if (!response.body) return
  try {
    for await (const event of readSse(response.body)) {
      o.signal.throwIfAborted() // events already received are not shown after an abort
      yield event
    }
  } catch {
    // The connection dropped or an event was garbled: what was yielded stands.
  }
  o.signal.throwIfAborted()
}
