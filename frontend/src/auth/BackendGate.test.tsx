import { QueryClientProvider } from '@tanstack/react-query'
import { act, render, screen } from '@testing-library/react'
import { MemoryRouter } from 'react-router-dom'
import { describe, expect, it, onTestFinished, vi } from 'vitest'
import { createQueryClient } from '@/api/queries'
import { BackendGate, GIVE_UP_MS, RETRY_MS } from './BackendGate'

const WAKING = 'Waking up the live demo, this can take a minute.'
const OFFLINE = 'The live demo is offline right now.'

type Answer = number | 'network'

/** Health answers in turn; the last one repeats. */
function setup(answers: Answer[]) {
  vi.useFakeTimers({ shouldAdvanceTime: true })
  onTestFinished(() => void vi.useRealTimers())
  const queue = [...answers]
  const fetch = vi.fn<(request: Request) => Promise<Response>>(async () => {
    const answer = queue.length > 1 ? queue.shift()! : queue[0]
    if (answer === 'network') throw new TypeError('Failed to fetch')
    return answer === 200
      ? Response.json({ status: 'ok' })
      : Response.json({ detail: 'nope' }, { status: answer })
  })
  vi.stubGlobal('fetch', fetch)
  render(
    <QueryClientProvider client={createQueryClient()}>
      <MemoryRouter>
        <BackendGate>
          <p>the app</p>
        </BackendGate>
      </MemoryRouter>
    </QueryClientProvider>,
  )
  return {
    fetch,
    setAnswers: (next: Answer[]) => queue.splice(0, queue.length, ...next),
  }
}

const pass = (ms: number) => act(() => vi.advanceTimersByTimeAsync(ms))

describe('BackendGate', () => {
  it('shows the app at once when the backend answers', async () => {
    const { fetch } = setup([200])
    expect(await screen.findByText('the app')).toBeInTheDocument()
    expect(screen.queryByText(WAKING)).not.toBeInTheDocument()
    const request = fetch.mock.calls[0][0]
    expect(new URL(request.url).pathname).toBe('/api/health')
    // The health check is public: no token goes with it.
    expect(request.headers.get('Authorization')).toBeNull()
  })

  it('says the demo is waking while it is asleep, then shows the app without a reload', async () => {
    const { fetch } = setup(['network', 'network', 200])
    expect(await screen.findByText(WAKING)).toBeInTheDocument()
    expect(screen.queryByText('the app')).not.toBeInTheDocument()
    await pass(RETRY_MS)
    expect(fetch).toHaveBeenCalledTimes(2)
    expect(screen.getByText(WAKING)).toBeInTheDocument()
    await pass(RETRY_MS)
    expect(await screen.findByText('the app')).toBeInTheDocument()
    expect(fetch).toHaveBeenCalledTimes(3)
    expect(screen.queryByText(WAKING)).not.toBeInTheDocument()
  })

  it('treats 502 and 503 as asleep', async () => {
    setup([502, 503, 200])
    expect(await screen.findByText(WAKING)).toBeInTheDocument()
    await pass(RETRY_MS)
    expect(screen.getByText(WAKING)).toBeInTheDocument()
    await pass(RETRY_MS)
    expect(await screen.findByText('the app')).toBeInTheDocument()
  })

  it.each([401, 404])('does not block on a %i from health', async (status) => {
    setup([status])
    expect(await screen.findByText('the app')).toBeInTheDocument()
    expect(screen.queryByText(WAKING)).not.toBeInTheDocument()
  })

  it('says the demo is offline after three minutes, and Try again starts the wait over', async () => {
    const { fetch, setAnswers } = setup(['network'])
    expect(await screen.findByText(WAKING)).toBeInTheDocument()
    await pass(GIVE_UP_MS - RETRY_MS)
    expect(screen.queryByText(OFFLINE)).not.toBeInTheDocument()
    await pass(RETRY_MS)
    expect(await screen.findByText(OFFLINE)).toBeInTheDocument()
    expect(screen.queryByText(WAKING)).not.toBeInTheDocument()
    expect(screen.getByRole('link', { name: 'Back to the home page' })).toHaveAttribute('href', '/')

    // No more asking while offline.
    const asked = fetch.mock.calls.length
    await pass(RETRY_MS * 3)
    expect(fetch).toHaveBeenCalledTimes(asked)

    // Try again: waiting again, with a fresh three minutes.
    await act(() => screen.getByRole('button', { name: 'Try again' }).click())
    expect(await screen.findByText(WAKING)).toBeInTheDocument()
    expect(fetch.mock.calls.length).toBeGreaterThan(asked)
    await pass(GIVE_UP_MS - RETRY_MS)
    expect(screen.queryByText(OFFLINE)).not.toBeInTheDocument()

    setAnswers([200])
    await pass(RETRY_MS)
    expect(await screen.findByText('the app')).toBeInTheDocument()
  })
})
