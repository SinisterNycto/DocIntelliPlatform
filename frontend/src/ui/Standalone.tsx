// A page that is not part of the app yet or any more: not found, failed, sign-in not set up.
// Public pages use it: no API client and no Clerk.
import type { ReactNode } from 'react'
import { Link } from 'react-router-dom'

export function Standalone({ children }: { children: ReactNode }) {
  return (
    <main className="app on-blue flex min-h-dvh flex-col items-center justify-center gap-6 bg-blue px-4 py-10">
      <Link to="/" className="text-xl font-extrabold tracking-tight text-white">
        DocIntelli
      </Link>
      <div className="on-white w-full max-w-md rounded-2xl bg-white p-6 text-ink shadow-page wrap-anywhere sm:p-8">
        {children}
      </div>
    </main>
  )
}
