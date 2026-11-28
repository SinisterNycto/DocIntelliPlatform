// The real provider, with Clerk replaced: tests never call Clerk.
import { act, render, screen, waitFor } from '@testing-library/react'
import type { ReactNode } from 'react'
import { createMemoryRouter, RouterProvider } from 'react-router-dom'
import { beforeEach, describe, expect, it, vi } from 'vitest'
import { useProjects } from '@/api/queries'
import { renderHookWithClient, renderRoute } from '@/test/render'
import AuthLayout from './AuthLayout'
import { useAuthToken, useUserId } from './provider'

const clerk = vi.hoisted(() => ({
  auth: {
    isLoaded: true,
    isSignedIn: false,
    userId: 'user_a',
    getToken: async () => 'clerk-token',
  },
  listeners: new Set<() => void>(),
  provider: [] as Record<string, unknown>[],
  signIn: [] as Record<string, unknown>[],
}))

vi.mock('@clerk/clerk-react', async () => {
  const { useSyncExternalStore } = await import('react')
  // Like Clerk, tells the components when the session changes.
  const subscribe = (listener: () => void) => {
    clerk.listeners.add(listener)
    return () => clerk.listeners.delete(listener)
  }
  return {
    ClerkProvider: ({ children, ...props }: { children: ReactNode }) => {
      clerk.provider.push(props)
      return children
    },
    SignIn: (props: Record<string, unknown>) => {
      clerk.signIn.push(props)
      return <p>Clerk sign-in form</p>
    },
    UserButton: () => null,
    useAuth: () => useSyncExternalStore(subscribe, () => clerk.auth),
  }
})

beforeEach(() => {
  clerk.auth = { ...clerk.auth, isLoaded: true, isSignedIn: false, userId: 'user_a' }
  clerk.provider.length = 0
  clerk.signIn.length = 0
})

describe('without a publishable key', () => {
  beforeEach(() => vi.stubEnv('VITE_CLERK_PUBLISHABLE_KEY', ''))

  it.each(['/app', '/app/p/p1', '/sign-in'])('%s says sign-in is not configured', async (path) => {
    renderRoute(path)
    expect(
      await screen.findByRole('heading', { level: 1, name: 'Sign-in is not configured' }),
    ).toBeInTheDocument()
    expect(clerk.provider).toHaveLength(0)
  })
})

describe('with a publishable key', () => {
  beforeEach(() => vi.stubEnv('VITE_CLERK_PUBLISHABLE_KEY', 'pk_test_fake'))

  it('sends a signed-out visitor to sign in and remembers where they were going', async () => {
    const { router } = renderRoute('/app/p/p1/sources')
    expect(await screen.findByText('Clerk sign-in form')).toBeInTheDocument()
    expect(router.state.location.pathname).toBe('/sign-in')
    expect(router.state.location.search).toBe('?redirect_url=%2Fapp%2Fp%2Fp1%2Fsources')
  })

  it('shows neither the page nor the form while Clerk loads', async () => {
    clerk.auth = { ...clerk.auth, isLoaded: false }
    const { router } = renderRoute('/app')
    // Past the router's own loading screen, to the one shown while Clerk loads.
    await waitFor(() => expect(clerk.provider).not.toHaveLength(0))
    expect(screen.getByRole('main', { name: 'Loading' })).toBeInTheDocument()
    expect(screen.queryByRole('heading', { name: 'Projects' })).not.toBeInTheDocument()
    expect(router.state.location.pathname).toBe('/app')
  })

  it('shows the page to a signed-in user', async () => {
    clerk.auth = { ...clerk.auth, isSignedIn: true }
    renderRoute('/app')
    expect(await screen.findByRole('heading', { level: 1, name: 'Projects' })).toBeInTheDocument()
    expect(clerk.provider.at(-1)).toMatchObject({
      publishableKey: 'pk_test_fake',
      afterSignOutUrl: '/',
    })
  })

  it('lets a new user sign up on the sign-in page and lands them in the app', async () => {
    renderRoute('/sign-in')
    expect(await screen.findByText('Clerk sign-in form')).toBeInTheDocument()
    expect(screen.getByRole('heading', { level: 1, name: 'Sign in' })).toBeInTheDocument()
    expect(clerk.signIn.at(-1)).toMatchObject({
      routing: 'path',
      path: '/sign-in',
      withSignUp: true,
      fallbackRedirectUrl: '/app',
    })
  })

  it("drops the cached data when the signed-in user changes", async () => {
    clerk.auth = { ...clerk.auth, isSignedIn: true }
    // The second user's request never answers, so anything shown would be from the cache.
    const fetch = vi
      .fn<(request: Request) => Promise<Response>>()
      .mockResolvedValueOnce(Response.json([{ id: 'p1', name: "A's project" }]))
      .mockReturnValue(new Promise(() => {}))
    vi.stubGlobal('fetch', fetch)
    function Probe() {
      return <p>{useProjects().data?.[0].name ?? 'no data'}</p>
    }
    const router = createMemoryRouter(
      [{ path: '/app', Component: AuthLayout, children: [{ index: true, Component: Probe }] }],
      { initialEntries: ['/app'] },
    )
    render(<RouterProvider router={router} />)
    expect(await screen.findByText("A's project")).toBeInTheDocument()

    // Another session takes over; isSignedIn never goes false.
    act(() => {
      clerk.auth = { ...clerk.auth, userId: 'user_b' }
      clerk.listeners.forEach((listener) => listener())
    })

    expect(screen.queryByText("A's project")).not.toBeInTheDocument()
    expect(screen.getByText('no data')).toBeInTheDocument()
    await waitFor(() => expect(fetch).toHaveBeenCalledTimes(2))
  })

  it('knows who is signed in', () => {
    clerk.auth = { ...clerk.auth, isSignedIn: true, userId: 'user_b' }
    const { result } = renderHookWithClient(() => useUserId())
    expect(result.current).toBe('user_b')
  })

  it('takes the API token from the Clerk session', async () => {
    const { result } = renderHookWithClient(() => useAuthToken())
    await expect(result.current()).resolves.toBe('clerk-token')
  })
})
