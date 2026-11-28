import { Button } from '@/ui/Button'
import { Notice } from '@/ui/Notice'
import { Skeleton } from '@/ui/Skeleton'

export function RouteLoading() {
  return (
    <main aria-busy="true" aria-label="Loading" className="mx-auto flex max-w-xl flex-col gap-3 px-6 py-24">
      <Skeleton className="h-7 w-48" />
      <Skeleton className="w-full" />
      <Skeleton className="w-2/3" />
    </main>
  )
}

/** Shown when a page fails to render or its code fails to download. */
export function RouteError() {
  return (
    <main className="mx-auto max-w-xl px-6 py-24">
      <h1 className="mb-4 text-2xl font-semibold">This page couldn't load</h1>
      <Notice
        tone="error"
        title="Something went wrong"
        action={
          <Button variant="secondary" onClick={() => window.location.reload()}>
            Reload
          </Button>
        }
      >
        Check your connection, then reload the page.
      </Notice>
    </main>
  )
}
