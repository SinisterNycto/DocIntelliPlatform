import { Link } from 'react-router-dom'
import { useTitle } from '@/ui/useTitle'

export default function NotFound() {
  useTitle('Page not found')
  return (
    <main className="mx-auto max-w-xl px-6 py-24">
      <h1 className="text-2xl font-semibold">Page not found</h1>
      <p className="mt-2 text-muted">There is nothing at this address.</p>
      <Link to="/" className="mt-4 inline-block font-semibold text-blue underline">
        Go to the home page
      </Link>
    </main>
  )
}
