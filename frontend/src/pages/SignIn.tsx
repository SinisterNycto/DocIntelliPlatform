import { Link } from 'react-router-dom'
import { AuthProvider, SignInScreen } from '@/auth/provider'
import { useTitle } from '@/ui/useTitle'

export default function SignIn() {
  useTitle('Sign in')
  return (
    <AuthProvider>
      <main className="app on-blue flex min-h-dvh flex-col items-center justify-center gap-6 bg-blue px-4 py-10 text-white">
        <Link to="/" className="text-xl font-extrabold tracking-tight">
          DocIntelli
        </Link>
        {/* The form shows its own title. */}
        <h1 className="sr-only">Sign in</h1>
        <div className="on-white flex justify-center text-ink">
          <SignInScreen />
        </div>
      </main>
    </AuthProvider>
  )
}
