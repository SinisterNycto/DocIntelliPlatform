// Stands in for provider.tsx in `vite --mode e2e` and in tests: always signed in.
// It is never part of a production build.
import type { ReactNode } from 'react'
import { Link } from 'react-router-dom'

export function AuthProvider({ children }: { children: ReactNode }) {
  return <>{children}</>
}

export function RequireSignIn({ children }: { children: ReactNode }) {
  return <>{children}</>
}

const getToken = async () => 'e2e-stub-token'

// oxlint-disable-next-line react/only-export-components
export function useAuthToken(): () => Promise<string | null> {
  return getToken
}

// Carries the marker CI looks for in dist: AuthLayout always bundles this one,
// while the token above is dropped until a page calls the API.
// oxlint-disable-next-line react/only-export-components
export function useUserId(): string | null {
  return 'e2e-stub-token-user'
}

export function SignInScreen() {
  return (
    <p className="on-white rounded-2xl bg-white p-6 text-ink shadow-page">
      Already signed in for testing.{' '}
      <Link to="/app" className="font-bold text-blue underline">
        Go to projects
      </Link>
    </p>
  )
}

export function AccountButton({ showName = false }: { showName?: boolean }) {
  return (
    <span className="inline-flex shrink-0 items-center gap-2.5">
      <span
        aria-hidden="true"
        className="grid size-7.5 place-items-center rounded-full bg-highlight text-[0.8125rem] font-extrabold text-ink"
      >
        T
      </span>
      <span className={showName ? undefined : 'sr-only'}>Test user</span>
    </span>
  )
}
