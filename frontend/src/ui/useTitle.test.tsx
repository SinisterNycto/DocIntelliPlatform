import { screen, waitFor } from '@testing-library/react'
import { beforeEach, describe, expect, it, vi } from 'vitest'
import { project, thread } from '@/features/chat/fixtures'
import { fakeApi, json } from '@/test/fakeApi'
import { renderRoute } from '@/test/render'

vi.mock('@/auth/provider', () => import('@/auth/provider.stub'))

const page = (items: unknown[]) => json({ items, next_cursor: null })

describe('document titles', () => {
  beforeEach(() => {
    document.title = 'DocIntelli'
    fakeApi({
      'GET /api/projects': () => json([project()]),
      'GET /api/projects/p1': () => json(project()),
      'GET /api/projects/p1/sources': () => json([]),
      'GET /api/projects/p1/documents': () => json([]),
      'GET /api/projects/p1/threads': () => page([thread()]),
      'GET /api/threads/t1/messages': () => page([]),
    })
  })

  it.each([
    ['/', 'Cited or refused answers · DocIntelli'],
    ['/eval', 'Eval results · DocIntelli'],
    ['/sign-in', 'Sign in · DocIntelli'],
    ['/app', 'Projects · DocIntelli'],
    ['/app/p/p1', 'New thread · DocIntelli'],
    ['/app/p/p1/t/t1', 'Message bodies · DocIntelli'],
    ['/app/p/p1/sources', 'Sources · HTTP project · DocIntelli'],
    ['/nope', 'Page not found · DocIntelli'],
  ])('names %s', async (path, title) => {
    renderRoute(path)
    await waitFor(() => expect(document.title).toBe(title))
  })

  it('follows the reader from one page to the next', async () => {
    const { router } = renderRoute('/eval')
    await waitFor(() => expect(document.title).toBe('Eval results · DocIntelli'))
    await router.navigate('/nope')
    await screen.findByRole('heading', { name: 'Page not found' })
    expect(document.title).toBe('Page not found · DocIntelli')
  })
})
