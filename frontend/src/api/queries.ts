import {
  QueryCache,
  QueryClient,
  skipToken,
  useInfiniteQuery,
  useQuery,
  useQueryClient,
  type InfiniteData,
} from '@tanstack/react-query'
import { isWorking } from '@/features/sources/status'
import { createApi, useApi, type Schema } from './client'
import { ApiError, toApiError, unwrap } from './errors'

/** `onSession(true)` when a query gets 401, `onSession(false)` when one succeeds. */
export function createQueryClient(onSession: (ended: boolean) => void = () => {}) {
  return new QueryClient({
    queryCache: new QueryCache({
      onError: (error) => {
        if (error instanceof ApiError && error.status === 401) onSession(true)
      },
      onSuccess: () => onSession(false),
    }),
    defaultOptions: {
      queries: {
        // One more try for a network or server failure; a 4xx would only fail again.
        retry: (failures, error) =>
          failures < 1 && !(error instanceof ApiError && error.status < 500),
      },
    },
  })
}

// What a host answers while the backend is asleep or starting (a free host spins it down).
const ASLEEP = new Set([502, 503, 504])

/**
 * Whether the backend is up: resolves with the status of `GET /api/health`, which is public, so
 * no token is sent. A network failure or an asleep status rejects; any other answer, even a 401
 * or 404, means something is there. No retries of its own: BackendGate decides when to ask again.
 */
export function useHealth(pollMs: number | false = false) {
  return useQuery({
    queryKey: ['health'],
    queryFn: async ({ signal }) => {
      const { response, error } = await createApi(async () => null).GET('/api/health', { signal })
      if (ASLEEP.has(response.status)) throw toApiError(response, error)
      return response.status
    },
    retry: false,
    // Once it answered, it is not asked again.
    staleTime: Infinity,
    refetchInterval: (query) => (query.state.data === undefined ? pollMs : false),
  })
}

/** The active workspace: whether the person may create projects and change what is in them. */
export function useWorkspace() {
  const api = useApi()
  return useQuery({
    queryKey: ['workspace'],
    queryFn: ({ signal }) => unwrap(api.GET('/api/workspace', { signal })),
  })
}

export function useProjects() {
  const api = useApi()
  return useQuery({
    queryKey: ['projects'],
    queryFn: ({ signal }) => unwrap(api.GET('/api/projects', { signal })),
  })
}

export function useProject(id: string) {
  const api = useApi()
  return useQuery({
    queryKey: ['projects', id],
    queryFn: ({ signal }) =>
      unwrap(api.GET('/api/projects/{project_id}', { params: { path: { project_id: id } }, signal })),
  })
}

const POLL_MS = 2000

/** Polls the two lists of a project while anything in either is unfinished (D10). */
function pollWhileWorking(client: QueryClient, projectId: string) {
  return () =>
    isWorking(
      client.getQueryData<Schema['SourceOut'][]>(['sources', projectId]) ?? [],
      client.getQueryData<Schema['DocumentOut'][]>(['documents', projectId]) ?? [],
    )
      ? POLL_MS
      : false
}

// A sync makes documents, and a finished document changes its source's counts. The other
// list may have been read before such a change, and polling can stop on that stale copy, so
// it is read again whenever one of these changes.
const syncState = (sources: Schema['SourceOut'][]) =>
  sources.map(({ id, sync }) => `${id} ${sync.status} ${sync.last_synced_at}`).join()
const documentState = (documents: Schema['DocumentOut'][]) =>
  documents.map(({ id, status }) => `${id} ${status}`).join()

export function useSources(projectId: string) {
  const api = useApi()
  const client = useQueryClient()
  return useQuery({
    queryKey: ['sources', projectId],
    queryFn: async ({ signal }) => {
      const sources = await unwrap(
        api.GET('/api/projects/{project_id}/sources', {
          params: { path: { project_id: projectId } },
          signal,
        }),
      )
      const before = client.getQueryData<Schema['SourceOut'][]>(['sources', projectId])
      if (before && syncState(before) !== syncState(sources)) {
        void client.invalidateQueries({ queryKey: ['documents', projectId] })
      }
      return sources
    },
    refetchInterval: pollWhileWorking(client, projectId),
  })
}

export function useDocuments(projectId: string) {
  const api = useApi()
  const client = useQueryClient()
  return useQuery({
    queryKey: ['documents', projectId],
    queryFn: async ({ signal }) => {
      const documents = await unwrap(
        api.GET('/api/projects/{project_id}/documents', {
          params: { path: { project_id: projectId } },
          signal,
        }),
      )
      const before = client.getQueryData<Schema['DocumentOut'][]>(['documents', projectId])
      if (before && documentState(before) !== documentState(documents)) {
        void client.invalidateQueries({ queryKey: ['sources', projectId] })
      }
      return documents
    },
    refetchInterval: pollWhileWorking(client, projectId),
  })
}

type Cursor = string | undefined

// The cache holds the pages; `data` is the flat list. Defined here so they are stable.
const newestFirst = (data: InfiniteData<Schema['ThreadPage']>) =>
  data.pages.flatMap((page) => page.items)
// Each later page is older than the one before it, and each page is oldest first.
const oldestFirst = (data: InfiniteData<Schema['MessagePage']>) =>
  data.pages.toReversed().flatMap((page) => page.items)

/** `data` is the threads, most recently active first; `fetchNextPage` loads older ones. */
export function useThreads(projectId: string | null) {
  const api = useApi()
  return useInfiniteQuery({
    queryKey: ['threads', projectId],
    queryFn:
      projectId === null
        ? skipToken
        : ({ pageParam, signal }: { pageParam: Cursor; signal: AbortSignal }) =>
            unwrap(
              api.GET('/api/projects/{project_id}/threads', {
                params: { path: { project_id: projectId }, query: { cursor: pageParam } },
                signal,
              }),
            ),
    initialPageParam: undefined as Cursor,
    getNextPageParam: (page) => page.next_cursor ?? undefined,
    select: newestFirst,
  })
}

/** `data` is the messages, oldest first; `fetchNextPage` loads earlier ones. */
export function useMessages(threadId: string | null) {
  const api = useApi()
  return useInfiniteQuery({
    queryKey: ['messages', threadId],
    queryFn:
      threadId === null
        ? skipToken
        : ({ pageParam, signal }: { pageParam: Cursor; signal: AbortSignal }) =>
            unwrap(
              api.GET('/api/threads/{thread_id}/messages', {
                params: { path: { thread_id: threadId }, query: { cursor: pageParam } },
                signal,
              }),
            ),
    initialPageParam: undefined as Cursor,
    getNextPageParam: (page) => page.next_cursor ?? undefined,
    select: oldestFirst,
  })
}

export function useChunk(chunkId: string | null) {
  const api = useApi()
  return useQuery({
    queryKey: ['chunk', chunkId],
    queryFn:
      chunkId === null
        ? skipToken
        : ({ signal }) =>
            unwrap(
              api.GET('/api/chunks/{chunk_id}', {
                params: { path: { chunk_id: chunkId } },
                signal,
              }),
            ),
  })
}

/** The caller's own access tokens in the active workspace. Never holds a token itself. */
export function useTokens() {
  const api = useApi()
  return useQuery({
    queryKey: ['tokens'],
    queryFn: ({ signal }) => unwrap(api.GET('/api/tokens', { signal })),
  })
}

const entries = (data: InfiniteData<Schema['AuditPage']>) => data.pages.flatMap((p) => p.items)

/** `data` is the activity entries, newest first; `fetchNextPage` loads older ones. Asks for
 * nothing until `enabled`, so a member who may not read it never sends the request. */
export function useAudit(enabled: boolean) {
  const api = useApi()
  return useInfiniteQuery({
    queryKey: ['audit'],
    queryFn: enabled
      ? ({ pageParam, signal }: { pageParam: Cursor; signal: AbortSignal }) =>
          unwrap(api.GET('/api/audit', { params: { query: { cursor: pageParam } }, signal }))
      : skipToken,
    initialPageParam: undefined as Cursor,
    getNextPageParam: (page) => page.next_cursor ?? undefined,
    select: entries,
  })
}
