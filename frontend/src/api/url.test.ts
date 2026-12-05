import { afterEach, describe, expect, it, vi } from 'vitest'

async function apiUrlWith(value: string): Promise<string> {
  vi.stubEnv('VITE_API_URL', value)
  vi.resetModules()
  const { API_URL } = await import('./url')
  return API_URL
}

describe('API_URL', () => {
  afterEach(() => {
    vi.unstubAllEnvs()
    vi.resetModules()
  })

  it('uses VITE_API_URL as given', async () => {
    expect(await apiUrlWith('https://api.example.com')).toBe('https://api.example.com')
  })

  it.each(['https://api.example.com/', 'https://api.example.com//'])(
    'drops trailing slashes from %s, so paths never start with //',
    async (value) => {
      expect(await apiUrlWith(value)).toBe('https://api.example.com')
    },
  )

  it('keeps a path prefix without its trailing slash', async () => {
    expect(await apiUrlWith('https://example.com/backend/')).toBe('https://example.com/backend')
  })

  it('falls back to the local backend in tests when unset', async () => {
    expect(await apiUrlWith('')).toBe('http://localhost:8000')
  })
})
