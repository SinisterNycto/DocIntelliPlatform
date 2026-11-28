import { describe, expect, it, vi } from 'vitest'
import { API_URL, createApi } from './client'

function stubFetch() {
  const fetch = vi.fn<(request: Request) => Promise<Response>>(async () => Response.json([]))
  vi.stubGlobal('fetch', fetch)
  return fetch
}

describe('createApi', () => {
  it('sends the token to the API', async () => {
    const fetch = stubFetch()
    await createApi(async () => 't1').GET('/api/projects')
    const request = fetch.mock.calls[0][0]
    expect(request.headers.get('Authorization')).toBe('Bearer t1')
    expect(request.url).toBe(`${API_URL}/api/projects`)
  })

  it('asks for the token on every request', async () => {
    const fetch = stubFetch()
    const getToken = vi.fn<() => Promise<string>>().mockResolvedValueOnce('t1').mockResolvedValue('t2')
    const api = createApi(getToken, 'http://api.test')
    await api.GET('/api/projects')
    await api.GET('/api/projects')
    expect(fetch.mock.calls[1][0].headers.get('Authorization')).toBe('Bearer t2')
    expect(fetch.mock.calls[1][0].url).toBe('http://api.test/api/projects')
  })

  it('sends no Authorization header without a token', async () => {
    const fetch = stubFetch()
    await createApi(async () => null).GET('/api/projects')
    expect(fetch.mock.calls[0][0].headers.has('Authorization')).toBe(false)
  })
})
