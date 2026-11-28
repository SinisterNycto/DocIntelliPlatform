import { act, waitFor } from '@testing-library/react'
import { describe, expect, it, vi } from 'vitest'
import { renderHookWithClient } from '@/test/render'
import {
  createQueryClient,
  useChunk,
  useDocuments,
  useMessages,
  useProject,
  useProjects,
  useSources,
  useThreads,
  useTrace,
} from './queries'

vi.mock('@/auth/provider', () => import('@/auth/provider.stub'))

function stubApi(respond: (url: URL) => Response) {
  const fetch = vi.fn<(request: Request) => Promise<Response>>(async (request) =>
    respond(new URL(request.url)),
  )
  vi.stubGlobal('fetch', fetch)
  return () => fetch.mock.calls.map(([r]) => new URL(r.url).pathname + new URL(r.url).search)
}

describe('query hooks', () => {
  it.each<[string, () => { isSuccess: boolean }, string, string[]]>([
    ['useProjects', () => useProjects(), '/api/projects', ['projects']],
    ['useProject', () => useProject('p1'), '/api/projects/p1', ['projects', 'p1']],
    ['useSources', () => useSources('p1'), '/api/projects/p1/sources', ['sources', 'p1']],
    ['useDocuments', () => useDocuments('p1'), '/api/projects/p1/documents', ['documents', 'p1']],
    ['useChunk', () => useChunk('c1'), '/api/chunks/c1', ['chunk', 'c1']],
    ['useTrace', () => useTrace('m1'), '/api/messages/m1/trace', ['trace', 'm1']],
  ])('%s reads its endpoint under its key', async (_name, hook, path, key) => {
    const calls = stubApi(() => Response.json({ id: 'x' }))
    const { result, client } = renderHookWithClient(hook)
    await waitFor(() => expect(result.current.isSuccess).toBe(true))
    expect(calls()).toEqual([path])
    expect(client.getQueryData(key)).toEqual({ id: 'x' })
  })

  it.each<[string, () => { fetchStatus: string }]>([
    ['useChunk', () => useChunk(null)],
    ['useTrace', () => useTrace(null)],
    ['useThreads', () => useThreads(null)],
    ['useMessages', () => useMessages(null)],
  ])('%s waits until there is an id', (_name, hook) => {
    const calls = stubApi(() => Response.json({}))
    const { result } = renderHookWithClient(hook)
    expect(result.current.fetchStatus).toBe('idle')
    expect(calls()).toEqual([])
  })

  it('lists threads newest first across pages', async () => {
    const calls = stubApi((url) =>
      url.searchParams.has('cursor')
        ? Response.json({ items: [{ id: 't1' }], next_cursor: null })
        : Response.json({ items: [{ id: 't3' }, { id: 't2' }], next_cursor: 'c2' }),
    )
    const { result, client } = renderHookWithClient(() => useThreads('p1'))
    await waitFor(() => expect(result.current.data?.map((t) => t.id)).toEqual(['t3', 't2']))
    expect(result.current.hasNextPage).toBe(true)
    await act(() => result.current.fetchNextPage())
    await waitFor(() => expect(result.current.data?.map((t) => t.id)).toEqual(['t3', 't2', 't1']))
    expect(result.current.hasNextPage).toBe(false)
    expect(calls()).toEqual(['/api/projects/p1/threads', '/api/projects/p1/threads?cursor=c2'])
    expect(client.getQueryData(['threads', 'p1'])).toBeDefined()
  })

  it('keeps messages oldest first when earlier ones load', async () => {
    stubApi((url) =>
      url.searchParams.has('cursor')
        ? Response.json({ items: [{ id: 'm1' }, { id: 'm2' }], next_cursor: null })
        : Response.json({ items: [{ id: 'm3' }, { id: 'm4' }], next_cursor: 'older' }),
    )
    const { result, client } = renderHookWithClient(() => useMessages('t1'))
    await waitFor(() => expect(result.current.data?.map((m) => m.id)).toEqual(['m3', 'm4']))
    await act(() => result.current.fetchNextPage())
    await waitFor(() =>
      expect(result.current.data?.map((m) => m.id)).toEqual(['m1', 'm2', 'm3', 'm4']),
    )
    expect(client.getQueryData(['messages', 't1'])).toBeDefined()
  })
})

describe('createQueryClient', () => {
  const retry = (status: number) => {
    const fetch = stubApi(() => Response.json({ detail: 'no' }, { status }))
    const client = createQueryClient()
    client.setDefaultOptions({ queries: { ...client.getDefaultOptions().queries, retryDelay: 0 } })
    return { fetch, client }
  }

  it.each([
    [404, 1],
    [429, 1],
    [503, 2],
  ])('tries a %i response %i time(s)', async (status, times) => {
    const { fetch, client } = retry(status)
    const { result } = renderHookWithClient(() => useProjects(), client)
    await waitFor(() => expect(result.current.isError).toBe(true))
    expect(fetch()).toHaveLength(times)
    expect(result.current.error).toMatchObject({ status })
  })

  it('reports an ended session, and its return', async () => {
    let status = 401
    stubApi(() => Response.json({ detail: 'invalid or expired token' }, { status }))
    const onSession = vi.fn()
    const client = createQueryClient(onSession)
    const { result } = renderHookWithClient(() => useProjects(), client)
    await waitFor(() => expect(onSession).toHaveBeenLastCalledWith(true))
    status = 200
    await act(() => result.current.refetch())
    expect(onSession).toHaveBeenLastCalledWith(false)
  })
})
