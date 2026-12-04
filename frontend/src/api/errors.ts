/** A failed API response. `status`, `requestId` and `retryAfterS` are what the server said. */
export class ApiError extends Error {
  status: number
  requestId: string | null
  retryAfterS: number | null

  constructor(
    message: string,
    status: number,
    requestId: string | null = null,
    retryAfterS: number | null = null,
  ) {
    super(message)
    this.name = 'ApiError'
    this.status = status
    this.requestId = requestId
    this.retryAfterS = retryAfterS
  }
}

type ErrorBody = { detail?: unknown; request_id?: unknown }

/** `body` is the API's `{detail, request_id}`, a 422 list, or whatever a proxy sent. */
export function toApiError(response: Response, body: unknown): ApiError {
  const { detail, request_id } = (typeof body === 'object' && body ? body : {}) as ErrorBody
  const message = Array.isArray(detail)
    ? detail.map((item: { msg?: string }) => item.msg).filter(Boolean).join('; ')
    : typeof detail === 'string'
      ? detail
      : ''
  const wait = Number.parseInt(response.headers.get('Retry-After') ?? '', 10)
  return new ApiError(
    message || `Request failed (${response.status})`,
    response.status,
    typeof request_id === 'string' ? request_id : response.headers.get('X-Request-ID'),
    Number.isNaN(wait) ? null : wait,
  )
}

/** The data of an openapi-fetch call, or an ApiError. */
export async function unwrap<T>(
  call: Promise<{ data?: T; error?: unknown; response: Response }>,
): Promise<T> {
  const { data, error, response } = await call
  if (!response.ok) throw toApiError(response, error)
  return data as T
}

/** The hosted demo's daily question limit: a 429 with this detail, unlike the per-minute limiter's. */
export const HOSTED_LIMIT_MESSAGE =
  "Today's question limit for the hosted demo is reached. Try again tomorrow, or run DocIntelli yourself."

const titles: Record<number, string> = {
  400: 'Check what you entered',
  403: 'Not allowed',
  404: 'Not found',
  409: "That can't be done right now",
  413: 'That file is too large',
  422: 'Check what you entered',
}

/** What to tell the user about any error. */
export function describeError(error: unknown): { title: string; detail: string } {
  // fetch rejects with a TypeError when no response arrives at all.
  if (error instanceof TypeError) {
    return { title: "Couldn't reach the server", detail: 'Check your connection and try again.' }
  }
  if (!(error instanceof ApiError)) return { title: 'Something went wrong', detail: 'Try again.' }

  const { status, message, requestId, retryAfterS } = error
  if (status === 401) return { title: 'Your session ended', detail: 'Sign in again to continue.' }
  if (status === 429 && message === HOSTED_LIMIT_MESSAGE) {
    return { title: 'Daily limit reached', detail: message }
  }
  if (status === 429) {
    const wait = retryAfterS === null ? 'a moment' : `${retryAfterS} second${retryAfterS === 1 ? '' : 's'}`
    return { title: 'Too many requests', detail: `Wait ${wait}, then try again.` }
  }
  if (status >= 500) {
    const id = requestId ? ` Request ID: ${requestId}` : ''
    return { title: 'The server had a problem', detail: `Try again in a moment.${id}` }
  }
  return { title: titles[status] ?? 'Something went wrong', detail: message }
}
