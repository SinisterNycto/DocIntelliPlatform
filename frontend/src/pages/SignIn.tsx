import { AuthProvider, SignInScreen } from '@/auth/provider'

export default function SignIn() {
  return (
    <AuthProvider>
      <main className="flex min-h-dvh flex-col items-center justify-center px-4 py-10">
        {/* The form shows its own title. */}
        <h1 className="sr-only">Sign in</h1>
        <SignInScreen />
      </main>
    </AuthProvider>
  )
}
