import { QueryClientProvider } from '@tanstack/react-query'
import { useState } from 'react'
import { Link, Outlet } from 'react-router-dom'
import { createQueryClient } from '@/api/queries'
import { AuthProvider, RequireSignIn, useUserId } from '@/auth/provider'
import { Notice } from '@/ui/Notice'

// Mounted only while signed in and keyed on the user, so cached data goes when the
// user leaves or another one takes over (Clerk can switch without signing out).
function SignedInArea() {
  const [ended, setEnded] = useState(false)
  const [client] = useState(() => createQueryClient(setEnded))
  return (
    <QueryClientProvider client={client}>
      {ended && (
        // Above the page, not instead of it: whatever was typed stays.
        <div className="px-6 pt-4">
          <Notice
            tone="error"
            title="Your session ended"
            action={
              <Link to="/sign-in" className="text-blue underline">
                Sign in again
              </Link>
            }
          />
        </div>
      )}
      <Outlet />
    </QueryClientProvider>
  )
}

function SignedInUser() {
  const userId = useUserId()
  return <SignedInArea key={userId} />
}

/** The route element above every /app page. */
export default function AuthLayout() {
  return (
    <AuthProvider>
      <RequireSignIn>
        <SignedInUser />
      </RequireSignIn>
    </AuthProvider>
  )
}
