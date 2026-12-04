import { describe, expect, it } from 'vitest'
import { ApiError, describeError, HOSTED_LIMIT_MESSAGE, toApiError, unwrap } from './errors'

const tooMany = () =>
  toApiError(new Response(null, { status: 429, headers: { 'Retry-After': '30' } }), {
    detail: 'rate limit exceeded',
    request_id: 'r1',
  })

describe('toApiError', () => {
  it('reads detail, request id and retry-after', () => {
    const e = tooMany()
    expect(e).toBeInstanceOf(ApiError)
    expect([e.status, e.retryAfterS, e.requestId, e.message]).toEqual([
      429,
      30,
      'r1',
      'rate limit exceeded',
    ])
  })

  it('joins the messages of a 422 body', () => {
    const e = toApiError(new Response(null, { status: 422 }), {
      detail: [
        { loc: ['body', 'name'], msg: 'Field required', type: 'missing' },
        { loc: ['body', 'url'], msg: 'Input should be a valid URL', type: 'url_parsing' },
      ],
    })
    expect(e.message).toBe('Field required; Input should be a valid URL')
  })

  it('copes with a body that is not the API shape', () => {
    const e = toApiError(
      new Response(null, { status: 502, headers: { 'X-Request-ID': 'h1' } }),
      '<html>Bad gateway</html>',
    )
    expect([e.message, e.requestId, e.retryAfterS]).toEqual(['Request failed (502)', 'h1', null])
  })
})

describe('describeError', () => {
  it('describes a network failure plainly', () => {
    expect(describeError(new TypeError('Failed to fetch')).title).toBe("Couldn't reach the server")
  })

  it('names the wait on 429', () => {
    expect(describeError(tooMany()).detail).toContain('30 seconds')
  })

  it('keeps "too many requests" for the per-minute limit', () => {
    expect(describeError(tooMany()).title).toBe('Too many requests')
  })

  it('says the hosted daily limit is reached, in the server words', () => {
    const e = toApiError(new Response(null, { status: 429, headers: { 'Retry-After': '3600' } }), {
      detail: HOSTED_LIMIT_MESSAGE,
    })
    expect(describeError(e)).toEqual({ title: 'Daily limit reached', detail: HOSTED_LIMIT_MESSAGE })
  })

  it('says the session ended on 401', () => {
    const e = toApiError(new Response(null, { status: 401 }), { detail: 'invalid or expired token' })
    expect(describeError(e).title).toBe('Your session ended')
  })

  it.each([403, 404, 409, 413, 422])('keeps the server message on %i', (status) => {
    const e = toApiError(new Response(null, { status }), { detail: 'project limit reached' })
    expect(describeError(e).detail).toBe('project limit reached')
  })

  it('gives the request id on a server error', () => {
    const e = toApiError(new Response(null, { status: 500 }), {
      detail: 'internal server error',
      request_id: 'r9',
    })
    expect(describeError(e).detail).toContain('r9')
  })

  it('has words for anything else', () => {
    expect(describeError('boom')).toEqual({ title: 'Something went wrong', detail: 'Try again.' })
  })
})

describe('unwrap', () => {
  it('returns the data of a successful response', async () => {
    const response = new Response(null, { status: 200 })
    await expect(unwrap(Promise.resolve({ data: [1], response }))).resolves.toEqual([1])
  })

  it('throws an ApiError for a failed response, even with an empty body', async () => {
    const response = new Response(null, { status: 503 })
    await expect(unwrap(Promise.resolve({ error: '', response }))).rejects.toMatchObject({
      name: 'ApiError',
      status: 503,
    })
  })
})
