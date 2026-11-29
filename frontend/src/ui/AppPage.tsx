// The frame of the signed-in pages. Not for public pages: AccountButton is Clerk's.
import type { ReactNode } from 'react'
import { Link } from 'react-router-dom'
import { AccountButton } from '@/auth/provider'

export type AppPageProps = {
  /** Where this page sits, shown in the header after the product name. */
  crumbs?: ReactNode
  /** The tinted column: beside the content on wide screens, below it on narrow ones. */
  aside: ReactNode
  children: ReactNode
}

export function AppPage({ crumbs, aside, children }: AppPageProps) {
  return (
    <div className="flex min-h-dvh flex-col">
      <header className="flex min-h-14 items-center gap-3 border-b px-4 py-2 sm:px-8">
        <Link
          to="/app"
          className="shrink-0 text-lg font-bold text-ink no-underline pointer-coarse:inline-flex pointer-coarse:min-h-11 pointer-coarse:items-center"
        >
          DocIntelli
        </Link>
        <div className="min-w-0 flex-1">{crumbs}</div>
        <AccountButton />
      </header>
      <main className="grid flex-1 grid-cols-[minmax(0,1fr)] lg:grid-cols-[minmax(0,1fr)_24rem]">
        <div className="min-w-0 px-4 py-6 sm:px-8">{children}</div>
        {aside && (
          <div className="border-t bg-tint px-4 py-6 sm:px-8 lg:border-t-0 lg:border-l lg:px-6">
            {aside}
          </div>
        )}
      </main>
    </div>
  )
}
