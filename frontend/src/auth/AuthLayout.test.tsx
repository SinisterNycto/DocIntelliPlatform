import { render, screen, waitFor } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { createMemoryRouter, RouterProvider } from 'react-router-dom'
import { describe, expect, it, vi } from 'vitest'
import { useProjects } from '@/api/queries'
import AuthLayout from './AuthLayout'
import type * as Real from './provider'
import * as stub from './provider.stub'

vi.mock('@/auth/provider', () => import('@/auth/provider.stub'))

// The e2e build swaps one module for the other, so they must offer the same things.
// `tsc -b` fails here if they drift.
stub satisfies typeof Real

function Probe() {
  const { data } = useProjects()
  return <p>{data ? 'loaded' : 'waiting'}</p>
}

const isHealth = (request: Request) => new URL(request.url).pathname === '/api/health'

/** `answer` is for every request but the health check, which says the backend is up. */
function stubFetch(answer: () => Promise<Response>) {
  const fetch = vi.fn<(request: Request) => Promise<Response>>(async (request) =>
    isHealth(request) ? Response.json({ status: 'ok' }) : answer(),
  )
  vi.stubGlobal('fetch', fetch)
  /** The requests other than the health check. */
  return () => fetch.mock.calls.map(([request]) => request).filter((r) => !isHealth(r))
}

function renderLayout(status: number) {
  const requests = stubFetch(async () =>
    status === 200
      ? Response.json([])
      : Response.json({ detail: 'invalid or expired token' }, { status }),
  )
  const router = createMemoryRouter(
    [{ path: '/app', Component: AuthLayout, children: [{ index: true, Component: Probe }] }],
    { initialEntries: ['/app'] },
  )
  render(<RouterProvider router={router} />)
  return requests
}

describe('AuthLayout', () => {
  it('says the session ended, with a sign-in link, when a query gets 401', async () => {
    renderLayout(401)
    expect(await screen.findByRole('alert')).toHaveTextContent('Your session ended')
    expect(screen.getByRole('link', { name: 'Sign in again' })).toHaveAttribute('href', '/sign-in')
    // The page stays, so nothing typed on it is lost.
    expect(screen.getByText('waiting')).toBeInTheDocument()
  })

  it('says nothing when queries succeed, using the stub token', async () => {
    const requests = renderLayout(200)
    expect(await screen.findByText('loaded')).toBeInTheDocument()
    expect(screen.queryByRole('alert')).not.toBeInTheDocument()
    expect(requests()[0].headers.get('Authorization')).toBe('Bearer e2e-stub-token')
  })

  it('shows no page while the backend is asleep', async () => {
    const asleep = vi.fn<(request: Request) => Promise<Response>>(async (request) =>
      isHealth(request) ? new Response(null, { status: 503 }) : Response.json([]),
    )
    vi.stubGlobal('fetch', asleep)
    const router = createMemoryRouter(
      [{ path: '/app', Component: AuthLayout, children: [{ index: true, Component: Probe }] }],
      { initialEntries: ['/app'] },
    )
    render(<RouterProvider router={router} />)
    expect(
      await screen.findByText('Waking up the live demo, this can take a minute.'),
    ).toBeInTheDocument()
    expect(screen.queryByText(/loaded|waiting/)).not.toBeInTheDocument()
    expect(asleep.mock.calls.every(([request]) => isHealth(request))).toBe(true)
  })

  it('clears what was loaded and goes to Projects when the stub workspace is switched', async () => {
    const requests = stubFetch(async () => Response.json([]))
    function Switcher() {
      return (
        <>
          <stub.WorkspaceSwitcher />
          <Probe />
        </>
      )
    }
    const router = createMemoryRouter(
      [
        {
          path: '/app',
          Component: AuthLayout,
          children: [
            { index: true, Component: Switcher },
            { path: 'p/:id', Component: Switcher },
          ],
        },
      ],
      { initialEntries: ['/app/p/p1'] },
    )
    render(<RouterProvider router={router} />)
    expect(await screen.findByText('loaded')).toBeInTheDocument()
    await userEvent.setup().click(screen.getByRole('button', { name: /member/i }))
    await waitFor(() => expect(router.state.location.pathname).toBe('/app'))
    expect(window.localStorage.getItem('stub.workspace')).toBe('member')
    // Read again, not taken from what the other workspace left in the cache.
    await waitFor(() => expect(requests()).toHaveLength(2))
  })
})
