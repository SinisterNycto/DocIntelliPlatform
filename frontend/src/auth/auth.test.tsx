// The real provider, with Clerk replaced: tests never call Clerk.
import { screen, waitFor } from '@testing-library/react'
import type { ReactNode } from 'react'
import { beforeEach, describe, expect, it, vi } from 'vitest'
import { renderHookWithClient, renderRoute } from '@/test/render'
import { useAuthToken } from './provider'

const clerk = vi.hoisted(() => ({
  auth: { isLoaded: true, isSignedIn: false, getToken: async () => 'clerk-token' },
  provider: [] as Record<string, unknown>[],
  signIn: [] as Record<string, unknown>[],
}))

vi.mock('@clerk/clerk-react', () => ({
  ClerkProvider: ({ children, ...props }: { children: ReactNode }) => {
    clerk.provider.push(props)
    return children
  },
  SignIn: (props: Record<string, unknown>) => {
    clerk.signIn.push(props)
    return <p>Clerk sign-in form</p>
  },
  UserButton: () => null,
  useAuth: () => clerk.auth,
}))

beforeEach(() => {
  clerk.auth = { ...clerk.auth, isLoaded: true, isSignedIn: false }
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

  it('takes the API token from the Clerk session', async () => {
    const { result } = renderHookWithClient(() => useAuthToken())
    await expect(result.current()).resolves.toBe('clerk-token')
  })
})
