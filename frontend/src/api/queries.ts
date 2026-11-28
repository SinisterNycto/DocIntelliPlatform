import {
  QueryCache,
  QueryClient,
  skipToken,
  useInfiniteQuery,
  useQuery,
  type InfiniteData,
} from '@tanstack/react-query'
import { useApi, type Schema } from './client'
import { ApiError, unwrap } from './errors'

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

export function useSources(projectId: string) {
  const api = useApi()
  return useQuery({
    queryKey: ['sources', projectId],
    queryFn: ({ signal }) =>
      unwrap(
        api.GET('/api/projects/{project_id}/sources', {
          params: { path: { project_id: projectId } },
          signal,
        }),
      ),
  })
}

export function useDocuments(projectId: string) {
  const api = useApi()
  return useQuery({
    queryKey: ['documents', projectId],
    queryFn: ({ signal }) =>
      unwrap(
        api.GET('/api/projects/{project_id}/documents', {
          params: { path: { project_id: projectId } },
          signal,
        }),
      ),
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

export function useTrace(messageId: string | null) {
  const api = useApi()
  return useQuery({
    queryKey: ['trace', messageId],
    queryFn:
      messageId === null
        ? skipToken
        : ({ signal }) =>
            unwrap(
              api.GET('/api/messages/{message_id}/trace', {
                params: { path: { message_id: messageId } },
                signal,
              }),
            ),
  })
}
