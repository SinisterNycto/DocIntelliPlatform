// A fake API on top of a stubbed `fetch`, for page tests. Call it before rendering.
import { vi } from 'vitest'

export type Call = {
  method: string
  path: string
  body: unknown
  request: Request
  /** The caller's own abort signal (the request's copy does not carry it). */
  signal: AbortSignal
}

/** Keys are "METHOD /path". A route that is not listed answers 404. */
export type Routes = Record<string, (call: Call) => Response | Promise<Response>>

export const json = (body: unknown, status = 200, headers?: Record<string, string>) =>
  Response.json(body, { status, headers })

async function readBody(request: Request): Promise<unknown> {
  // Multipart bodies are not read: with jsdom's File inside Node's Request that never ends.
  const type = request.headers.get('Content-Type') ?? ''
  return type.startsWith('application/json') ? request.clone().json() : null
}

/** The workspace every page asks for; a test that cares about it lists its own. */
const personalWorkspace: Routes = {
  'GET /api/workspace': () => json({ org_id: null, can_manage: true }),
}

/** Returns the calls made and the (live) routes, so a test can change an answer. */
export function fakeApi(given: Routes) {
  const routes: Routes = { ...personalWorkspace, ...given }
  const calls: Call[] = []
  vi.stubGlobal(
    'fetch',
    // The typed client passes a Request; the answer stream passes a URL and options.
    vi.fn(async (input: Request | string, init?: RequestInit) => {
      // Node's Request refuses jsdom's AbortSignal, so the signal is kept apart.
      const request =
        input instanceof Request ? input : new Request(input, { ...init, signal: null })
      const call: Call = {
        signal: init?.signal ?? request.signal,
        method: request.method,
        path: new URL(request.url).pathname,
        body: await readBody(request),
        request,
      }
      calls.push(call)
      const route = routes[`${call.method} ${call.path}`]
      return route ? route(call) : json({ detail: 'not found' }, 404)
    }),
  )
  const made = (key: string) => calls.filter((c) => `${c.method} ${c.path}` === key)
  return { calls, made, routes }
}
