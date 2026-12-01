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

function renderLayout(status: number) {
  const fetch = vi.fn<(request: Request) => Promise<Response>>(async () =>
    status === 200
      ? Response.json([])
      : Response.json({ detail: 'invalid or expired token' }, { status }),
  )
  vi.stubGlobal('fetch', fetch)
  const router = createMemoryRouter(
    [{ path: '/app', Component: AuthLayout, children: [{ index: true, Component: Probe }] }],
    { initialEntries: ['/app'] },
  )
  render(<RouterProvider router={router} />)
  return fetch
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
    const fetch = renderLayout(200)
    expect(await screen.findByText('loaded')).toBeInTheDocument()
    expect(screen.queryByRole('alert')).not.toBeInTheDocument()
    expect(fetch.mock.calls[0][0].headers.get('Authorization')).toBe('Bearer e2e-stub-token')
  })

  it('clears what was loaded and goes to Projects when the stub workspace is switched', async () => {
    const fetch = vi.fn<(request: Request) => Promise<Response>>(async () => Response.json([]))
    vi.stubGlobal('fetch', fetch)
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
    await waitFor(() => expect(fetch).toHaveBeenCalledTimes(2))
  })
})
