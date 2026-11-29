// The only module that imports Clerk. `vite --mode e2e` swaps it for
// provider.stub.tsx, so always import it as '@/auth/provider'.
import { ClerkProvider, SignIn, UserButton, useAuth } from '@clerk/clerk-react'
import { useCallback, type ReactNode } from 'react'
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

/** Who is signed in. Whatever holds one user's data is keyed on this. */
// oxlint-disable-next-line react/only-export-components
export function useUserId(): string | null {
  return useAuth().userId ?? null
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
