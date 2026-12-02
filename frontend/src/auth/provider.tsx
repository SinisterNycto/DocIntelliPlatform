// The only module that imports Clerk. `vite --mode e2e` swaps it for
// provider.stub.tsx, so always import it as '@/auth/provider'.
import {
  ClerkProvider,
  OrganizationSwitcher,
  SignIn,
  UserButton,
  useAuth,
  useOrganization,
  useUser,
} from '@clerk/clerk-react'
import { useCallback, useEffect, useMemo, type ReactNode } from 'react'
import { Link, Navigate, useLocation, useNavigate } from 'react-router-dom'
import { RouteLoading } from '@/pages/RouteStates'
import { Standalone } from '@/ui/Standalone'

const appearance = {
  variables: {
    colorPrimary: '#1b4fd8',
    colorText: '#131a2b',
    borderRadius: '0.625rem',
    fontFamily: '"Public Sans Variable", ui-sans-serif, system-ui, sans-serif',
  },
}

// On the blue rail the name is white, after the picture.
const railAccount = {
  elements: {
    userButtonBox: { flexDirection: 'row-reverse' as const, gap: '0.625rem' },
    userButtonOuterIdentifier: { color: '#ffffff', fontWeight: 700, paddingLeft: 0 },
  },
}

// The workspace button on the rail: white on the blue, with the menu itself left as Clerk draws it.
const railWorkspace = {
  elements: {
    rootBox: { width: '100%' },
    organizationSwitcherTrigger: {
      width: '100%',
      minHeight: '2.75rem',
      justifyContent: 'space-between',
      padding: '0.375rem 0.5rem',
      color: '#ffffff',
      '&:hover, &:focus-visible': { backgroundColor: 'rgb(255 255 255 / 0.14)' },
      '& .cl-organizationPreviewMainIdentifier': { color: '#ffffff', fontWeight: 700 },
      '& .cl-organizationPreviewSecondaryIdentifier': { color: '#ffffff' },
      '& .cl-organizationSwitcherTriggerIcon': { color: '#ffffff' },
    },
  },
}

// On the page, in the Projects header of a narrow screen: the same size as a button there.
const pageWorkspace = {
  elements: {
    organizationSwitcherTrigger: { minHeight: '2.75rem' },
  },
}

export function AuthProvider({ children }: { children: ReactNode }) {
  const navigate = useNavigate()
  const publishableKey = import.meta.env.VITE_CLERK_PUBLISHABLE_KEY
  if (!publishableKey) {
    return (
      <Standalone>
        <h1 className="text-[1.625rem] leading-[1.15] font-extrabold tracking-[-0.025em]">
          Sign-in is not configured
        </h1>
        <p className="mt-2 text-muted">
          Set <code>VITE_CLERK_PUBLISHABLE_KEY</code> in <code>frontend/.env.local</code>, then
          restart the app.
        </p>
        <p className="mt-4">
          <Link to="/" className="font-bold text-blue underline">
            Go to the home page
          </Link>
        </p>
      </Standalone>
    )
  }
  return (
    <ClerkProvider
      publishableKey={publishableKey}
      appearance={appearance}
      afterSignOutUrl="/"
      routerPush={(to) => navigate(to)}
      routerReplace={(to) => navigate(to, { replace: true })}
    >
      {children}
    </ClerkProvider>
  )
}

/** Renders `children` for a signed-in user; sends anyone else to sign in. */
export function RequireSignIn({ children }: { children: ReactNode }) {
  const { isLoaded, isSignedIn } = useAuth()
  const { pathname, search } = useLocation()
  if (!isLoaded) return <RouteLoading />
  if (!isSignedIn) {
    const back = new URLSearchParams({ redirect_url: pathname + search })
    return <Navigate replace to={{ pathname: '/sign-in', search: back.toString() }} />
  }
  return <>{children}</>
}

/** The function that gets the current session token, for API requests. */
// oxlint-disable-next-line react/only-export-components
export function useAuthToken(): () => Promise<string | null> {
  const { getToken } = useAuth()
  return useCallback(() => getToken(), [getToken])
}

/**
 * Whose data is on screen: the person, and the organization when one is chosen. Whatever holds
 * one workspace's data is keyed on this. Clerk can change it without signing out.
 */
// oxlint-disable-next-line react/only-export-components
export function useWorkspaceKey(): string | null {
  const { userId, orgId } = useAuth()
  if (!userId) return null
  return orgId ? `${userId}:${orgId}` : userId
}

const FORMER_MEMBER = 'Former member'

/** A person's name from their ID, as the active workspace knows it. */
// oxlint-disable-next-line react/only-export-components
export function useMemberNames(): (userId: string) => string {
  const { user } = useUser()
  const { memberships } = useOrganization({
    memberships: { infinite: true, pageSize: 100, keepPreviousData: true },
  })
  // A large organization comes in pages; read them all.
  const more = memberships?.hasNextPage && !memberships.isFetching
  const fetchNext = memberships?.fetchNext
  useEffect(() => {
    if (more) void fetchNext?.()
  }, [more, fetchNext])

  const people = memberships?.data
  const names = useMemo(() => {
    const byId = new Map<string, string>()
    // An account made with an email address only has no full name.
    if (user) {
      byId.set(
        user.id,
        user.fullName || user.username || user.primaryEmailAddress?.emailAddress || 'You',
      )
    }
    for (const { publicUserData } of people ?? []) {
      if (!publicUserData?.userId) continue
      const { userId, firstName, lastName, identifier } = publicUserData
      byId.set(userId, [firstName, lastName].filter(Boolean).join(' ') || identifier)
    }
    return byId
  }, [people, user])
  return useCallback((userId: string) => names.get(userId) ?? FORMER_MEMBER, [names])
}

export function SignInScreen() {
  return (
    <SignIn
      routing="path"
      path="/sign-in"
      withSignUp
      fallbackRedirectUrl="/app"
      signUpFallbackRedirectUrl="/app"
    />
  )
}

/** `showName`: the person's name beside the picture, for the foot of the rail. */
export function AccountButton({ showName = false }: { showName?: boolean }) {
  return <UserButton showName={showName} appearance={showName ? railAccount : undefined} />
}

/**
 * Switches between the personal workspace and the person's organizations, and creates one.
 * `placement="rail"` is white on the blue rail; `"page"` is for the narrow screen's Projects
 * header, because Clerk's menu is drawn outside the drawer and could not be used there.
 */
export function WorkspaceSwitcher({ placement = 'rail' }: { placement?: 'rail' | 'page' }) {
  return (
    <OrganizationSwitcher
      hidePersonal={false}
      // Switching ends up on Projects whatever these say (AuthLayout); the paths just agree.
      afterSelectOrganizationUrl="/app"
      afterSelectPersonalUrl="/app"
      afterCreateOrganizationUrl="/app"
      appearance={placement === 'rail' ? railWorkspace : pageWorkspace}
    />
  )
}
