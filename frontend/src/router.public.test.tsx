// Public routes must work without Clerk: any import of it here fails the test.
// It builds its own router: test/render.tsx imports the API client, which imports Clerk.
import { render, screen } from '@testing-library/react'
import { createMemoryRouter, RouterProvider } from 'react-router-dom'
import { describe, expect, it, vi } from 'vitest'
import { routes } from './router'

vi.mock('@clerk/clerk-react', () => {
  throw new Error('Clerk was imported')
})

describe('public routes', () => {
  it.each([
    ['/', 'Answers from your documents, cited or refused'],
    ['/eval', 'Evaluation'],
    ['/nope', 'Page not found'],
  ])('renders %s without Clerk', async (path, heading) => {
    vi.stubEnv('VITE_CLERK_PUBLISHABLE_KEY', '')
    render(<RouterProvider router={createMemoryRouter(routes, { initialEntries: [path] })} />)
    expect(await screen.findByRole('heading', { level: 1, name: heading })).toBeInTheDocument()
  })
})
