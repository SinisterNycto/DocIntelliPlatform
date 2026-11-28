import { describe, expect, it, vi } from 'vitest'
import { ApiError } from './errors'
import { readSse, streamAnswer, type StreamEvent } from './stream'
import { API_URL } from './url'

type Chunk = string | Uint8Array

const encoder = new TextEncoder()
const bytes = (chunk: Chunk) => (typeof chunk === 'string' ? encoder.encode(chunk) : chunk)

/** A body that delivers these chunks, then ends, or fails with `error`. */
function body(chunks: Chunk[], error?: unknown) {
  let next = 0
  return new ReadableStream<Uint8Array>({
    pull(controller) {
      if (next < chunks.length) controller.enqueue(bytes(chunks[next++]))
      else if (error) controller.error(error)
      else controller.close()
    },
  })
}

async function collect(events: AsyncIterable<StreamEvent>) {
  const all: StreamEvent[] = []
  for await (const event of events) all.push(event)
  return all
}

const frame = (name: string, data: unknown) => `event: ${name}\ndata: ${JSON.stringify(data)}\n\n`
const token = (text: string) => frame('token', { text })
const tokenEvent = (text: string) => ({ type: 'token', data: { text } })

describe('readSse', () => {
  it('reads two events from one chunk', async () => {
    const done = { message_id: 'm1', grounded: true, refused: false }
    expect(await collect(readSse(body([token('a') + frame('done', done)])))).toEqual([
      tokenEvent('a'),
      { type: 'done', data: done },
    ])
  })

  it.each([
    ['\\n', '\n'],
    ['\\r\\n', '\r\n'],
    ['\\r', '\r'],
  ])('reads an event split at every byte, with %s line ends', async (_name, end) => {
    const text = 'café → ok'
    // A trailing comment, so that a final "\r" is known to be a whole line end.
    const wire = bytes((token(text) + ': ping\n').replaceAll('\n', end))
    for (let at = 1; at < wire.length; at++) {
      const events = await collect(readSse(body([wire.slice(0, at), wire.slice(at)])))
      expect(events, `split at byte ${at}`).toEqual([tokenEvent(text)])
    }
  })

  it('reads an event delivered one byte at a time', async () => {
    const wire = bytes(token('é→😀'))
    const chunks = Array.from(wire, (byte) => Uint8Array.of(byte))
    expect(await collect(readSse(body(chunks)))).toEqual([tokenEvent('é→😀')])
  })

  it('joins the data lines of one event', async () => {
    const wire = 'event: token\ndata: {"text":\ndata: "a"}\n\n'
    expect(await collect(readSse(body([wire])))).toEqual([tokenEvent('a')])
  })

  it('ignores comment lines', async () => {
    const wire = ': ping\n\n' + 'event: token\n: ping\ndata: {"text":"a"}\n\n' + ': ping\n\n'
    expect(await collect(readSse(body([wire])))).toEqual([tokenEvent('a')])
  })

  it('ignores unknown and unnamed events', async () => {
    const wire = 'event: usage\ndata: not json\n\n' + 'data: {"text":"x"}\n\n' + token('a')
    expect(await collect(readSse(body([wire])))).toEqual([tokenEvent('a')])
  })

  it('does not carry an event name over to the next event', async () => {
    const wire = token('a') + 'data: {"text":"b"}\n\n'
    expect(await collect(readSse(body([wire])))).toEqual([tokenEvent('a')])
  })

  it.each(['event: token\ndata: {"te', 'event: token\ndata: {"text":"b"}\n'])(
    'drops the trailing partial event %j',
    async (partial) => {
      expect(await collect(readSse(body([token('a'), partial])))).toEqual([tokenEvent('a')])
    },
  )

  it('passes on a read error, after the events before it', async () => {
    const events = readSse(body([token('a')], new TypeError('network error')))
    expect((await events.next()).value).toEqual(tokenEvent('a'))
    await expect(events.next()).rejects.toThrow('network error')
  })

  it('cancels the body when the reader stops early', async () => {
    const cancel = vi.fn()
    const stream = new ReadableStream<Uint8Array>({
      start: (controller) => controller.enqueue(bytes(token('a'))),
      cancel,
    })
    for await (const event of readSse(stream)) {
      expect(event).toEqual(tokenEvent('a'))
      break
    }
    expect(cancel).toHaveBeenCalled()
  })
})

describe('streamAnswer', () => {
  function stubFetch(respond: (url: string, init: RequestInit) => Response | Promise<Response>) {
    const fetch = vi.fn(async (url: string, init: RequestInit) => respond(url, init))
    vi.stubGlobal('fetch', fetch)
    return fetch
  }

  const ask = (signal = new AbortController().signal, token: string | null = 't1') =>
    streamAnswer({ token, threadId: 'th1', content: 'why?', signal, baseUrl: 'http://api.test' })

  /** A response that stays open after these chunks and fails when the request is aborted. */
  function openUntilAborted(chunks: string[]) {
    return (_url: string, init: RequestInit) =>
      new Response(
        new ReadableStream<Uint8Array>({
          start(controller) {
            for (const chunk of chunks) controller.enqueue(bytes(chunk))
            const signal = init.signal!
            signal.addEventListener('abort', () => controller.error(signal.reason))
          },
        }),
      )
  }

  it('posts the question with the token and yields the events', async () => {
    const fetch = stubFetch(() => new Response(body([token('a')])))
    const controller = new AbortController()
    expect(await collect(ask(controller.signal))).toEqual([tokenEvent('a')])
    const [url, init] = fetch.mock.calls[0]
    expect(url).toBe('http://api.test/api/threads/th1/messages')
    expect(init.method).toBe('POST')
    expect(init.signal).toBe(controller.signal)
    expect(init.body).toBe('{"content":"why?"}')
    expect(new Headers(init.headers).get('Authorization')).toBe('Bearer t1')
    expect(new Headers(init.headers).get('Content-Type')).toBe('application/json')
  })

  it('sends no Authorization header without a token', async () => {
    const fetch = stubFetch(() => new Response(body([])))
    await collect(ask(undefined, null))
    expect(new Headers(fetch.mock.calls[0][1].headers).has('Authorization')).toBe(false)
  })

  it('uses the API address by default', async () => {
    const fetch = stubFetch(() => new Response(body([])))
    const signal = new AbortController().signal
    await collect(streamAnswer({ token: null, threadId: 'th1', content: 'q', signal }))
    expect(fetch.mock.calls[0][0]).toBe(`${API_URL}/api/threads/th1/messages`)
  })

  it('throws an ApiError for a non-2xx response', async () => {
    stubFetch(() =>
      Response.json(
        { detail: 'too many requests', request_id: 'r1' },
        { status: 429, headers: { 'Retry-After': '7' } },
      ),
    )
    const error = await collect(ask()).catch((e: unknown) => e)
    expect(error).toBeInstanceOf(ApiError)
    expect(error).toMatchObject({
      status: 429,
      message: 'too many requests',
      requestId: 'r1',
      retryAfterS: 7,
    })
  })

  it('throws an ApiError when the error body is not JSON', async () => {
    stubFetch(() => new Response('<h1>Bad gateway</h1>', { status: 502 }))
    await expect(collect(ask())).rejects.toMatchObject({ name: 'ApiError', status: 502 })
  })

  it('passes on a request that got no response', async () => {
    stubFetch(() => Promise.reject(new TypeError('Failed to fetch')))
    await expect(collect(ask())).rejects.toBeInstanceOf(TypeError)
  })

  it('ends normally when the connection drops mid-answer', async () => {
    const half = bytes(token('b')).slice(0, 10)
    stubFetch(() => new Response(body([token('a'), half], new TypeError('network error'))))
    expect(await collect(ask())).toEqual([tokenEvent('a')])
  })

  it('ends normally at an event that cannot be read, keeping what came before', async () => {
    stubFetch(() => new Response(body([token('a'), 'event: token\ndata: {\n\n', token('c')])))
    expect(await collect(ask())).toEqual([tokenEvent('a')])
  })

  it('throws AbortError when aborted while waiting for the next event', async () => {
    stubFetch(openUntilAborted([token('a')]))
    const controller = new AbortController()
    const events = ask(controller.signal)
    expect((await events.next()).value).toEqual(tokenEvent('a'))
    const waiting = events.next()
    controller.abort()
    await expect(waiting).rejects.toMatchObject({ name: 'AbortError' })
  })

  it('yields nothing more once aborted, even if more had arrived', async () => {
    stubFetch(openUntilAborted([token('a') + token('b')]))
    const controller = new AbortController()
    const events = ask(controller.signal)
    expect((await events.next()).value).toEqual(tokenEvent('a'))
    controller.abort()
    await expect(events.next()).rejects.toMatchObject({ name: 'AbortError' })
  })

  it('passes on the AbortError of a request aborted before the response', async () => {
    stubFetch((_url, init) => Promise.reject(init.signal!.reason))
    const controller = new AbortController()
    controller.abort()
    await expect(collect(ask(controller.signal))).rejects.toMatchObject({ name: 'AbortError' })
  })
})

describe('streamAnswer: onOpen', () => {
  const ask = (onOpen: () => void) =>
    streamAnswer({
      token: null,
      threadId: 'th1',
      content: 'q',
      signal: new AbortController().signal,
      baseUrl: 'http://api.test',
      onOpen,
    })

  it('says the question was taken as soon as the response is OK, before any event', async () => {
    let send!: () => void
    const open = new ReadableStream<Uint8Array>({
      start(controller) {
        send = () => {
          controller.enqueue(encoder.encode(token('a')))
          controller.close()
        }
      },
    })
    vi.stubGlobal(
      'fetch',
      vi.fn(async () => new Response(open)),
    )
    const onOpen = vi.fn()
    const first = ask(onOpen).next()
    await vi.waitFor(() => expect(onOpen).toHaveBeenCalledOnce())
    send()
    expect((await first).value).toEqual(tokenEvent('a'))
  })

  it.each([401, 409, 429])('does not say so for a %s', async (status) => {
    vi.stubGlobal(
      'fetch',
      vi.fn(async () => Response.json({ detail: 'no' }, { status })),
    )
    const onOpen = vi.fn()
    await expect(ask(onOpen).next()).rejects.toBeInstanceOf(ApiError)
    expect(onOpen).not.toHaveBeenCalled()
  })
})
