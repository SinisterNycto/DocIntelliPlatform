import { Button } from '@/ui/Button'
import { Notice } from '@/ui/Notice'
import { Skeleton } from '@/ui/Skeleton'

export function RouteLoading() {
  return (
    <main
      aria-busy="true"
      aria-label="Loading"
      className="app flex min-h-dvh items-start justify-center bg-page px-4 pt-24"
    >
      <div className="card flex w-full max-w-md flex-col gap-3 p-6">
        <Skeleton className="h-6 w-48" />
        <Skeleton className="w-full" />
        <Skeleton className="w-2/3" />
      </div>
    </main>
  )
}

/** Shown when a page fails to render or its code fails to download. */
export function RouteError() {
  // Not Standalone: its link would be inside the router state that has just failed.
  return (
    <main className="app flex min-h-dvh items-start justify-center bg-page px-4 pt-24">
      <div className="card w-full max-w-md p-6">
        <h1 className="mb-4 text-[1.625rem] leading-[1.15] font-extrabold tracking-[-0.025em]">
          This page couldn't load
        </h1>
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
      </div>
    </main>
  )
}
