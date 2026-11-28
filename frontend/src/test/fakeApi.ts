// A fake API on top of a stubbed `fetch`, for page tests. Call it before rendering.
import { vi } from 'vitest'

export type Call = { method: string; path: string; body: unknown; request: Request }

/** Keys are "METHOD /path". A route that is not listed answers 404. */
export type Routes = Record<string, (call: Call) => Response | Promise<Response>>

export const json = (body: unknown, status = 200, headers?: Record<string, string>) =>
  Response.json(body, { status, headers })

async function readBody(request: Request): Promise<unknown> {
  // Multipart bodies are not read: with jsdom's File inside Node's Request that never ends.
  const type = request.headers.get('Content-Type') ?? ''
  return type.startsWith('application/json') ? request.clone().json() : null
}

/** Returns the calls made and the (live) routes, so a test can change an answer. */
export function fakeApi(routes: Routes) {
  const calls: Call[] = []
  vi.stubGlobal(
    'fetch',
    vi.fn(async (request: Request) => {
      const call: Call = {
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
