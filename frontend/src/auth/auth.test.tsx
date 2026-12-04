// The real provider, with Clerk replaced: tests never call Clerk.
import { act, render, screen, waitFor } from '@testing-library/react'
import type { ReactNode } from 'react'
import { createMemoryRouter, RouterProvider } from 'react-router-dom'
import { beforeEach, describe, expect, it, vi } from 'vitest'
import { useProjects } from '@/api/queries'
import { renderHookWithClient, renderRoute } from '@/test/render'
import AuthLayout from './AuthLayout'
import { useAuthToken, useMemberNames, useWorkspaceKey, WorkspaceSwitcher } from './provider'

const clerk = vi.hoisted(() => ({
  auth: {
    isLoaded: true,
    isSignedIn: false,
    userId: 'user_a',
    orgId: null as string | null,
    getToken: async () => 'clerk-token',
  },
  user: { id: 'user_a', fullName: 'Ada Lovelace' } as {
    id: string
    fullName: string | null
    username?: string | null
    primaryEmailAddress?: { emailAddress: string } | null
  },
  members: [] as {
    publicUserData: { userId: string; firstName: string | null; lastName: string | null; identifier: string }
  }[],
  switcher: [] as Record<string, unknown>[],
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
    OrganizationSwitcher: (props: Record<string, unknown>) => {
      clerk.switcher.push(props)
      return <p>Clerk workspace switcher</p>
    },
    useUser: () => ({ user: clerk.user }),
    useOrganization: () => ({
      memberships: { data: clerk.members, hasNextPage: false, isFetching: false, fetchNext: () => {} },
    }),
    useAuth: () => useSyncExternalStore(subscribe, () => clerk.auth),
  }
})

const isHealth = (request: Request) => new URL(request.url).pathname === '/api/health'

/**
 * The health check says the backend is up; every other request gets `answers` in turn, then
 * never answers. Returns how many requests other than the health check were made.
 */
function stubFetch(...answers: Response[]) {
  const fetch = vi.fn<(request: Request) => Promise<Response>>((request) => {
    if (isHealth(request)) return Promise.resolve(Response.json({ status: 'ok' }))
    const next = answers.shift()
    return next ? Promise.resolve(next) : new Promise(() => {})
  })
  vi.stubGlobal('fetch', fetch)
  return () => fetch.mock.calls.filter(([request]) => !isHealth(request)).length
}

beforeEach(() => {
  clerk.user = { id: 'user_a', fullName: 'Ada Lovelace' }
  clerk.auth = { ...clerk.auth, isLoaded: true, isSignedIn: false, userId: 'user_a', orgId: null }
  clerk.members = []
  clerk.switcher.length = 0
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
  beforeEach(() => {
    vi.stubEnv('VITE_CLERK_PUBLISHABLE_KEY', 'pk_test_fake')
    stubFetch()
  })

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
    const requests = stubFetch(Response.json([{ id: 'p1', name: "A's project" }]))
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
    await waitFor(() => expect(requests()).toBe(2))
  })

  it('keys data on the person in the personal workspace and on the person and organization in one', () => {
    clerk.auth = { ...clerk.auth, isSignedIn: true, userId: 'user_b', orgId: null }
    const personal = renderHookWithClient(() => useWorkspaceKey())
    expect(personal.result.current).toBe('user_b')
    clerk.auth = { ...clerk.auth, orgId: 'org_1' }
    const shared = renderHookWithClient(() => useWorkspaceKey())
    expect(shared.result.current).toBe('user_b:org_1')
  })

  it('has no workspace key while nobody is signed in', () => {
    clerk.auth = { ...clerk.auth, userId: null as unknown as string }
    expect(renderHookWithClient(() => useWorkspaceKey()).result.current).toBeNull()
  })

  it('drops the cached data and lands on Projects when the workspace changes', async () => {
    clerk.auth = { ...clerk.auth, isSignedIn: true }
    stubFetch(Response.json([{ id: 'p1', name: 'Personal project' }]))
    function Probe() {
      return <p>{useProjects().data?.[0].name ?? 'no data'}</p>
    }
    const router = createMemoryRouter(
      [
        {
          path: '/app',
          Component: AuthLayout,
          children: [
            { index: true, Component: Probe },
            { path: 'p/:id', Component: Probe },
          ],
        },
      ],
      { initialEntries: ['/app/p/p1'] },
    )
    render(<RouterProvider router={router} />)
    expect(await screen.findByText('Personal project')).toBeInTheDocument()

    // Same person, another organization: Clerk keeps the session.
    act(() => {
      clerk.auth = { ...clerk.auth, orgId: 'org_1' }
      clerk.listeners.forEach((listener) => listener())
    })

    expect(screen.queryByText('Personal project')).not.toBeInTheDocument()
    await waitFor(() => expect(router.state.location.pathname).toBe('/app'))
    expect(screen.getByText('no data')).toBeInTheDocument()
  })

  it('shows Clerk\'s organization switcher with the personal account in it', () => {
    render(<WorkspaceSwitcher />)
    expect(screen.getByText('Clerk workspace switcher')).toBeInTheDocument()
    expect(clerk.switcher.at(-1)).toMatchObject({ hidePersonal: false })
  })

  it('names members, and says "Former member" for anyone it does not know', () => {
    clerk.auth = { ...clerk.auth, isSignedIn: true, orgId: 'org_1' }
    clerk.members = [
      { publicUserData: { userId: 'user_a', firstName: 'Ada', lastName: 'Lovelace', identifier: 'ada@x.test' } },
      { publicUserData: { userId: 'user_c', firstName: null, lastName: null, identifier: 'cy@x.test' } },
    ]
    const { result } = renderHookWithClient(() => useMemberNames())
    expect(result.current('user_a')).toBe('Ada Lovelace')
    expect(result.current('user_c')).toBe('cy@x.test')
    expect(result.current('user_gone')).toBe('Former member')
  })

  it('names the person themselves in a personal workspace', () => {
    clerk.auth = { ...clerk.auth, isSignedIn: true, orgId: null }
    const { result } = renderHookWithClient(() => useMemberNames())
    expect(result.current('user_a')).toBe('Ada Lovelace')
    expect(result.current('user_gone')).toBe('Former member')
  })

  it.each([
    ['their username', { fullName: null, username: 'ada', primaryEmailAddress: { emailAddress: 'ada@x.test' } }, 'ada'],
    ['their email address', { fullName: null, username: null, primaryEmailAddress: { emailAddress: 'ada@x.test' } }, 'ada@x.test'],
    ['"You"', { fullName: null, username: null, primaryEmailAddress: null }, 'You'],
  ])('names the person by %s when their profile has no full name', (_, profile, expected) => {
    clerk.user = { id: 'user_a', ...profile }
    clerk.auth = { ...clerk.auth, isSignedIn: true, orgId: null }
    const { result } = renderHookWithClient(() => useMemberNames())
    expect(result.current('user_a')).toBe(expected)
    expect(result.current('user_gone')).toBe('Former member')
  })

  it('takes the API token from the Clerk session', async () => {
    const { result } = renderHookWithClient(() => useAuthToken())
    await expect(result.current()).resolves.toBe('clerk-token')
  })
})
