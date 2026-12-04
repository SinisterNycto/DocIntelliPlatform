import { render, screen } from '@testing-library/react'
import { createMemoryRouter, matchRoutes, RouterProvider } from 'react-router-dom'
import { beforeEach, describe, expect, it, vi } from 'vitest'
import { RouteError, RouteLoading } from './pages/RouteStates'
import { routes } from './router'

// Signed in, without Clerk. router.public.test.tsx guards the public routes.
vi.mock('@/auth/provider', () => import('@/auth/provider.stub'))

function renderAt(path: string) {
  const router = createMemoryRouter(routes, { initialEntries: [path] })
  render(<RouterProvider router={router} />)
}

const pageHeading = (name: string) => screen.findByRole('heading', { level: 1, name })

describe('router', () => {
  // Pages ask the API for their data; here it never answers, so nothing leaves the machine.
  // Only the health check does, so the signed-in pages are shown.
  beforeEach(() => {
    vi.stubGlobal(
      'fetch',
      vi.fn((request: Request) =>
        new URL(request.url).pathname === '/api/health'
          ? Promise.resolve(Response.json({ status: 'ok' }))
          : new Promise<Response>(() => {}),
      ),
    )
  })

  it('shows "Page not found" with a link home for an unknown path', async () => {
    renderAt('/nope')
    expect(await pageHeading('Page not found')).toBeInTheDocument()
    expect(screen.getByRole('link', { name: 'Go to the home page' })).toHaveAttribute('href', '/')
  })

  it.each([
    ['/sign-in', 'Sign in'],
    ['/sign-in/factor-one', 'Sign in'],
    ['/app', 'Projects'],
    ['/app/p/p1', 'New chat'],
    ['/app/p/p1/t/t1', 'Conversation'],
    ['/app/p/p1/sources', 'Sources'],
  ])('routes %s to the %s page', async (path, heading) => {
    renderAt(path)
    expect(await pageHeading(heading)).toBeInTheDocument()
  })

  it.each([
    '/sign-in',
    '/app',
    '/app/p/p1',
    '/app/p/p1/t/t1',
    '/app/p/p1/sources',
  ])('lazy loads %s', (path) => {
    expect(matchRoutes(routes, path)?.at(-1)?.route.lazy).toBeTypeOf('function')
  })

  it('puts every /app page behind the lazy auth layout', () => {
    expect(matchRoutes(routes, '/app/p/p1')?.at(-2)?.route.lazy).toBeTypeOf('function')
  })

  it('offers a reload when a page fails to load', async () => {
    // React Router logs the failure it hands to the error screen.
    vi.spyOn(console, 'error').mockImplementation(() => {})
    const router = createMemoryRouter([
      {
        path: '/',
        lazy: () => Promise.reject(new Error('chunk')),
        ErrorBoundary: RouteError,
        HydrateFallback: RouteLoading,
      },
    ])
    render(<RouterProvider router={router} />)
    expect(await pageHeading("This page couldn't load")).toBeInTheDocument()
    expect(screen.getByRole('button', { name: 'Reload' })).toBeInTheDocument()
  })
})
