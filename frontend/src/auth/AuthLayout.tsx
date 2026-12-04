import { QueryClientProvider } from '@tanstack/react-query'
import { useEffect, useState } from 'react'
import { Link, Outlet, useNavigate } from 'react-router-dom'
import { createQueryClient } from '@/api/queries'
import { BackendGate } from '@/auth/BackendGate'
import { AuthProvider, RequireSignIn, useWorkspaceKey } from '@/auth/provider'
import { Notice } from '@/ui/Notice'

// Mounted only while signed in and keyed on the workspace, so cached data goes when the user
// leaves, another one takes over (Clerk can switch without signing out) or the same person
// moves to another organization.
function SignedInArea() {
  const [ended, setEnded] = useState(false)
  const [client] = useState(() => createQueryClient(setEnded))
  return (
    <QueryClientProvider client={client}>
      <div className="app">
        {ended && (
          // Above the page, not instead of it: whatever was typed stays.
          <div className="bg-page px-4 py-3">
            <Notice
              tone="error"
              title="Your session ended"
              action={
                <Link to="/sign-in" className="font-bold text-blue underline">
                  Sign in again
                </Link>
              }
            />
          </div>
        )}
        <Outlet />
      </div>
    </QueryClientProvider>
  )
}

function SignedInUser() {
  const key = useWorkspaceKey()
  const navigate = useNavigate()
  const [shown, setShown] = useState(key)
  // A page of the old workspace is not asked for again in the new one: it would say "not found".
  const switched = key !== null && shown !== null && key !== shown
  useEffect(() => {
    if (key === null || key === shown) return
    if (switched) void navigate('/app', { replace: true })
    setShown(key)
  }, [switched, key, shown, navigate])
  return switched ? null : <SignedInArea key={key} />
}

/** The route element above every /app page. */
export default function AuthLayout() {
  // The backend is checked once per visit, not again for each workspace: its own client.
  const [health] = useState(() => createQueryClient())
  return (
    <AuthProvider>
      <RequireSignIn>
        <QueryClientProvider client={health}>
          <BackendGate>
            <SignedInUser />
          </BackendGate>
        </QueryClientProvider>
      </RequireSignIn>
    </AuthProvider>
  )
}
