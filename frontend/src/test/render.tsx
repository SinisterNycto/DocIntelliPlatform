// How tests render the app. A test that renders anything behind sign-in puts this
// at its top, so no test reaches Clerk:
//   vi.mock('@/auth/provider', () => import('@/auth/provider.stub'))
// Fake the API with vi.stubGlobal('fetch', ...) before rendering.
import { QueryClientProvider, type QueryClient } from '@tanstack/react-query'
import { render, renderHook } from '@testing-library/react'
import type { ReactNode } from 'react'
import { createMemoryRouter, RouterProvider } from 'react-router-dom'
import { createQueryClient } from '@/api/queries'
import { routes } from '@/router'

/** The whole app at `path`. Returns the router, to assert where a test ended up. */
export function renderRoute(path: string) {
  const router = createMemoryRouter(routes, { initialEntries: [path] })
  return { router, ...render(<RouterProvider router={router} />) }
}

function testClient() {
  const client = createQueryClient()
  client.setDefaultOptions({ queries: { retry: false } })
  return client
}

/** A hook with a query client that does not retry. */
export function renderHookWithClient<T>(hook: () => T, client: QueryClient = testClient()) {
  const wrapper = ({ children }: { children: ReactNode }) => (
    <QueryClientProvider client={client}>{children}</QueryClientProvider>
  )
  return { client, ...renderHook(hook, { wrapper }) }
}
