import { render, screen } from '@testing-library/react'
import { createMemoryRouter, matchRoutes, RouterProvider } from 'react-router-dom'
import { describe, expect, it, vi } from 'vitest'
import { RouteError, RouteLoading } from './pages/RouteStates'
import { routes } from './router'

// Any import of Clerk from a public route fails the test that triggers it.
vi.mock('@clerk/clerk-react', () => {
  throw new Error('Clerk was imported')
})

function renderAt(path: string) {
  const router = createMemoryRouter(routes, { initialEntries: [path] })
  render(<RouterProvider router={router} />)
}

const pageHeading = (name: string) => screen.findByRole('heading', { level: 1, name })

describe('router', () => {
  it('shows "Page not found" with a link home for an unknown path', async () => {
    renderAt('/nope')
    expect(await pageHeading('Page not found')).toBeInTheDocument()
    expect(screen.getByRole('link', { name: 'Go to the home page' })).toHaveAttribute('href', '/')
  })

  it('renders / without a Clerk publishable key', async () => {
    vi.stubEnv('VITE_CLERK_PUBLISHABLE_KEY', '')
    renderAt('/')
    expect(await pageHeading('DocIntelli')).toBeInTheDocument()
  })

  it.each([
    ['/eval', 'Evaluation'],
    ['/sign-in', 'Sign in'],
    ['/sign-in/factor-one', 'Sign in'],
    ['/app', 'Projects'],
    ['/app/p/p1', 'Workspace'],
    ['/app/p/p1/t/t1', 'Workspace'],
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
