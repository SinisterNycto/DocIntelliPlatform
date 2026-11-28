import { beforeEach, describe, expect, it, vi } from 'vitest'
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

describe('the default API address', () => {
  // API_URL is read when the module loads, so each case loads it afresh.
  beforeEach(() => vi.resetModules())

  async function load(env: { url?: string; dev: boolean; mode: string }) {
    vi.stubEnv('VITE_API_URL', env.url ?? '')
    vi.stubEnv('DEV', env.dev)
    vi.stubEnv('MODE', env.mode)
    return import('./client')
  }

  it.each([
    ['the dev server', true, 'development'],
    ['an e2e build', false, 'e2e'],
  ])('is the local backend on %s', async (_name, dev, mode) => {
    expect((await load({ dev, mode })).API_URL).toBe('http://localhost:8000')
  })

  it("is the page's own origin in a production build without VITE_API_URL", async () => {
    const fetch = stubFetch()
    const client = await load({ dev: false, mode: 'production' })
    expect(client.API_URL).toBe(window.location.origin)
    await client.createApi(async () => 't1').GET('/api/projects')
    expect(fetch.mock.calls[0][0].url).toBe(`${window.location.origin}/api/projects`)
    expect(window.location.origin).not.toBe('http://localhost:8000')
  })

  it('is VITE_API_URL when set', async () => {
    const client = await load({ url: 'https://api.example.test', dev: false, mode: 'production' })
    expect(client.API_URL).toBe('https://api.example.test')
  })
})
