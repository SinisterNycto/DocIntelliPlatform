// A hand-driven `text/event-stream` answer for fakeApi: the test says when each event arrives.
import { act } from '@testing-library/react'
import type { Call } from './fakeApi'

export function fakeStream() {
  const encoder = new TextEncoder()
  let controller!: ReadableStreamDefaultController<Uint8Array>
  const body = new ReadableStream<Uint8Array>({
    start(c) {
      controller = c
    },
  })
  const stream = {
    /** The caller's abort signal, once it has asked. */
    signal: null as AbortSignal | null,
    /** Use as the route. An abort errors the body, as fetch does. */
    respond: (call: Call) => {
      stream.signal = call.signal
      call.signal.addEventListener('abort', () => {
        try {
          controller.error(new DOMException('Aborted', 'AbortError'))
        } catch {
          // Already closed.
        }
      })
      return new Response(body, {
        headers: { 'Content-Type': 'text/event-stream' },
      })
    },
    async send(event: string, data: unknown) {
      await act(async () => {
        controller.enqueue(encoder.encode(`event: ${event}\ndata: ${JSON.stringify(data)}\n\n`))
        await new Promise((resolve) => setTimeout(resolve, 0))
      })
    },
    /** Ends the body, whether or not a `done` or `error` event was sent. */
    async close() {
      await act(async () => {
        controller.close()
        await new Promise((resolve) => setTimeout(resolve, 0))
      })
    },
  }
  return stream
}
