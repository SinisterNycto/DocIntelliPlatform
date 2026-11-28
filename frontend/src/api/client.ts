import createClient from 'openapi-fetch'
import { useMemo } from 'react'
import { useAuthToken } from '@/auth/provider'
import type { components, paths } from './schema'
import { API_URL } from './url'

export type Schema = components['schemas']

export { API_URL }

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
