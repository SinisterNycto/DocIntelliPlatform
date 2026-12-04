// Checked when Vite loads its config, before anything is built.

/**
 * A production build must know where the API is. Without it the app would fall back to the
 * page's own origin, which is only right when the API is served from the same host, so the
 * build stops instead. An empty value (as in .env.example) counts as unset.
 */
export function assertApiUrl(mode: string, env: Record<string, string | undefined>): void {
  if (mode === 'production' && !env.VITE_API_URL) {
    throw new Error('VITE_API_URL must be set for a production build')
  }
}
