// Stands in for provider.tsx in `vite --mode e2e` and in tests: always signed in.
// It is never part of a production build.
import { useCallback, useSyncExternalStore, type ReactNode } from 'react'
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

// The stub's workspace, which an e2e test or a page test sets with
// window.localStorage["stub.workspace"] = "personal" | "admin" | "member".
const WORKSPACE = 'stub.workspace'
const WORKSPACES = [
  ['personal', 'Personal account'],
  ['admin', 'Acme team (admin)'],
  ['member', 'Acme team (member)'],
] as const
type StubWorkspace = (typeof WORKSPACES)[number][0]

const USER = 'e2e-stub-token-user'
const listeners = new Set<() => void>()

function readWorkspace(): StubWorkspace {
  const value = window.localStorage.getItem(WORKSPACE)
  return value === 'admin' || value === 'member' ? value : 'personal'
}

function subscribe(listener: () => void) {
  listeners.add(listener)
  window.addEventListener('storage', listener)
  return () => {
    listeners.delete(listener)
    window.removeEventListener('storage', listener)
  }
}

const useStubWorkspace = () => useSyncExternalStore(subscribe, readWorkspace)

// Carries the marker CI looks for in dist: AuthLayout always bundles this one,
// while the token above is dropped until a page calls the API.
// oxlint-disable-next-line react/only-export-components
export function useWorkspaceKey(): string | null {
  const workspace = useStubWorkspace()
  return workspace === 'personal' ? USER : `${USER}:org_${workspace}`
}

// oxlint-disable-next-line react/only-export-components
export function useMemberNames(): (userId: string) => string {
  return useCallback((userId: string) => (userId === USER ? 'Test user' : 'Former member'), [])
}

/** Three buttons stand in for Clerk's menu. */
export function WorkspaceSwitcher({ placement = 'rail' }: { placement?: 'rail' | 'page' }) {
  const current = useStubWorkspace()
  const onRail = placement === 'rail'
  return (
    <div
      role="group"
      aria-label="Switch workspace"
      className={onRail ? 'flex flex-col gap-1 text-[0.8125rem]' : 'flex flex-wrap gap-1'}
    >
      {WORKSPACES.map(([value, label]) => (
        <button
          key={value}
          type="button"
          aria-pressed={current === value}
          onClick={() => {
            window.localStorage.setItem(WORKSPACE, value)
            listeners.forEach((listener) => listener())
          }}
          className={`rounded-[9px] px-2.5 py-1 text-left font-bold pointer-coarse:min-h-11 ${
            current === value
              ? 'bg-white text-navy'
              : onRail
                ? 'text-white hover:bg-white/14'
                : 'text-ink shadow-[inset_0_0_0_1px_var(--color-line)]'
          }`}
        >
          {label}
        </button>
      ))}
    </div>
  )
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
