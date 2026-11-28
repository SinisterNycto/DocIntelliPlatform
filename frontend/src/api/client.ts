import createClient from 'openapi-fetch'
import { useMemo } from 'react'
import { useAuthToken } from '@/auth/provider'
import type { components, paths } from './schema'

export type Schema = components['schemas']

// The local backend is only a default for development and the e2e build: a production
// build without VITE_API_URL must not send tokens to the visitor's own machine, so it
// uses the page's origin. `||`, so an empty value from .env.example counts as unset.
const local = import.meta.env.DEV || import.meta.env.MODE === 'e2e'
export const API_URL: string =
  import.meta.env.VITE_API_URL || (local ? 'http://localhost:8000' : window.location.origin)

/** The typed API client. The token is asked for per request: Clerk's are short-lived. */
export function createApi(getToken: () => Promise<string | null>, baseUrl = API_URL) {
  const api = createClient<paths>({ baseUrl })
  api.use({
    async onRequest({ request }) {
      const token = await getToken()
      if (token) request.headers.set('Authorization', `Bearer ${token}`)
      return request
    },
  })
  return api
}

export function useApi() {
  const getToken = useAuthToken()
  return useMemo(() => createApi(getToken), [getToken])
}
