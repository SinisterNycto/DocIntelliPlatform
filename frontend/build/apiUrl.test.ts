import { describe, expect, it } from 'vitest'
import { assertApiUrl } from './apiUrl.ts'

describe('assertApiUrl', () => {
  it('refuses a production build without VITE_API_URL', () => {
    expect(() => assertApiUrl('production', {})).toThrow(
      'VITE_API_URL must be set for a production build',
    )
    // .env.example leaves it empty, which counts as unset.
    expect(() => assertApiUrl('production', { VITE_API_URL: '' })).toThrow(
      'VITE_API_URL must be set for a production build',
    )
  })

  it('lets a production build with the address through', () => {
    expect(() => assertApiUrl('production', { VITE_API_URL: 'https://x' })).not.toThrow()
  })

  it('does not ask for it in the other modes', () => {
    expect(() => assertApiUrl('e2e', {})).not.toThrow()
    expect(() => assertApiUrl('development', {})).not.toThrow()
  })
})
