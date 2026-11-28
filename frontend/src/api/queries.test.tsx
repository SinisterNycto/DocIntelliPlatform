import { act, waitFor } from '@testing-library/react'
import { describe, expect, it, onTestFinished, vi } from 'vitest'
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
    // The polled lists are looked through, so they have to be lists.
    const body = key[0] === 'sources' || key[0] === 'documents' ? [] : { id: 'x' }
    const calls = stubApi(() => Response.json(body))
    const { result, client } = renderHookWithClient(hook)
    await waitFor(() => expect(result.current.isSuccess).toBe(true))
    expect(calls()).toEqual([path])
    expect(client.getQueryData(key)).toEqual(body)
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

describe('polling while work is unfinished', () => {
  const idle = { id: 's1', sync: { status: 'idle', last_synced_at: 'a' }, documents: { working: 0 } }

  function setup() {
    vi.useFakeTimers({ shouldAdvanceTime: true })
    onTestFinished(() => void vi.useRealTimers())
    const state = { sources: [idle] as unknown[], documents: [] as unknown[] }
    const calls = stubApi((url) =>
      Response.json(url.pathname.endsWith('/sources') ? state.sources : state.documents),
    )
    const count = (name: string) => calls().filter((path) => path.endsWith(name)).length
    const view = renderHookWithClient(() => ({
      sources: useSources('p1'),
      documents: useDocuments('p1'),
    }))
    const loaded = () =>
      waitFor(() => {
        expect(view.result.current.sources.data).toBeDefined()
        expect(view.result.current.documents.data).toBeDefined()
      })
    return { ...view, state, count, loaded }
  }
  const pass = (ms: number) => act(() => vi.advanceTimersByTimeAsync(ms))

  it('does not poll when everything is finished', async () => {
    const { count, loaded } = setup()
    await loaded()
    await pass(7000)
    expect([count('/sources'), count('/documents')]).toEqual([1, 1])
  })

  it('polls both every 2 seconds while a document is unfinished, then stops', async () => {
    const { state, count, loaded } = setup()
    state.documents = [{ id: 'd1', status: 'embedding' }]
    await loaded()
    await pass(1500)
    expect([count('/sources'), count('/documents')]).toEqual([1, 1])
    await pass(600)
    expect([count('/sources'), count('/documents')]).toEqual([2, 2])

    state.documents = [{ id: 'd1', status: 'ready' }]
    await pass(2100)
    const settled = [count('/sources'), count('/documents')]
    await pass(10_000)
    expect([count('/sources'), count('/documents')]).toEqual(settled)
  })

  it('reads the documents again when a sync ends, however old the list was', async () => {
    const { state, count, loaded, result, client } = setup()
    state.sources = [{ ...idle, sync: { status: 'running', last_synced_at: null } }]
    await loaded()
    // The sync finished and made a document that the last documents read did not have.
    state.sources = [idle]
    state.documents = [{ id: 'd1', status: 'ready' }]
    await act(() => client.refetchQueries({ queryKey: ['sources', 'p1'] }))
    await waitFor(() => expect(result.current.documents.data).toHaveLength(1))
    expect(count('/documents')).toBeGreaterThanOrEqual(2)
  })

  it('reads the sources again when a document finishes, so their counts match', async () => {
    const { state, count, loaded, client } = setup()
    state.documents = [{ id: 'd1', status: 'indexing' }]
    await loaded()
    state.documents = [{ id: 'd1', status: 'ready' }]
    await act(() => client.refetchQueries({ queryKey: ['documents', 'p1'] }))
    await waitFor(() => expect(count('/sources')).toBe(2))
  })
})
