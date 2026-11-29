// The frame of the signed-in pages: the rail beside the page, or on a phone a blue bar whose
// button opens the rail as a drawer. Not for public pages: AccountButton is Clerk's.
import { Menu } from 'lucide-react'
import { useEffect, useRef, useState, type ReactNode } from 'react'
import { Link } from 'react-router-dom'
import { AccountButton } from '@/auth/provider'
import { AppRail, type RailPlace } from './AppRail'
import { cn } from './cn'
import { Drawer } from './Drawer'
import { useLayout } from './useLayout'

export type AppShellProps = RailPlace & {
  /** Under the rail's links: the chat's conversations. */
  rail?: ReactNode
  /** In the phone's bar, in place of the product name. */
  barTitle?: ReactNode
  /** The page is one screen high and scrolls inside itself. */
  fill?: boolean
  children: ReactNode
}

export function AppShell({ rail, barTitle, fill = false, children, ...place }: AppShellProps) {
  const phone = useLayout() === 'phone'
  const [menuOpen, setMenuOpen] = useState(false)
  const menuButton = useRef<HTMLButtonElement>(null)
  // An overlay does not come back by itself when the screen is narrow again.
  useEffect(() => {
    if (!phone) setMenuOpen(false)
  }, [phone])

  return (
    <div className={cn('flex bg-page', phone && 'flex-col', fill ? 'h-dvh' : 'min-h-dvh')}>
      {phone ? (
        <header className="on-blue flex shrink-0 items-center gap-2 bg-blue px-3 py-1.5 text-white">
          <button
            ref={menuButton}
            type="button"
            aria-label="Menu"
            aria-haspopup="dialog"
            onClick={() => setMenuOpen(true)}
            className="-ml-1.5 grid size-11 shrink-0 place-items-center rounded-[10px] hover:bg-white/14"
          >
            <Menu aria-hidden="true" className="size-5" />
          </button>
          <div className="min-w-0 flex-1">
            {barTitle ?? (
              <Link
                to="/app"
                className="inline-flex min-h-11 items-center text-[1.0625rem] font-extrabold"
              >
                DocIntelli
              </Link>
            )}
          </div>
          <AccountButton />
        </header>
      ) : (
        <AppRail
          {...place}
          // Stays in view while a long page scrolls.
          className="sticky top-0 h-dvh w-60 shrink-0 max-lg:landscape:w-48 lg:w-52 xl:w-58"
        >
          {rail}
        </AppRail>
      )}

      <div className="flex min-h-0 min-w-0 flex-1 flex-col">{children}</div>

      {phone && (
        <Drawer
          side="left"
          label="Menu"
          open={menuOpen}
          onClose={() => setMenuOpen(false)}
          initialFocus="[data-drawer-close]"
          returnFocus={() => menuButton.current}
        >
          <div
            className="flex min-h-0 flex-1 flex-col"
            // A link goes somewhere, so the drawer gets out of the way.
            onClick={(event) => {
              if ((event.target as Element).closest('a[href]')) setMenuOpen(false)
            }}
          >
            <AppRail {...place} className="flex-1" onClose={() => setMenuOpen(false)}>
              {rail}
            </AppRail>
          </div>
        </Drawer>
      )}
    </div>
  )
}
