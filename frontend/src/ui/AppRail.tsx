// The blue side rail of every signed-in screen: the product, the project, where to go, what the
// page adds (the chat's conversations) and the account.
import type { LucideIcon } from 'lucide-react'
import { ChevronDown, FileText, Globe, History, MessageSquare, Plug, X } from 'lucide-react'
import type { ReactNode } from 'react'
import { Link, useNavigate } from 'react-router-dom'
import { useProjects, useWorkspace } from '@/api/queries'
import { AccountButton, WorkspaceSwitcher } from '@/auth/provider'
import { cn } from './cn'

export type RailPlace = {
  current: 'projects' | 'chat' | 'sources' | 'tools' | 'activity'
  /** The chosen project; without one there is no switcher, Chat or Sources. */
  project?: { id: string; name: string | undefined }
  /** The open conversation, on the chat screen. */
  threadId?: string | null
}

export type AppRailProps = RailPlace & {
  /** Under the links. */
  children?: ReactNode
  className?: string
  /** In a drawer: a Close button takes the account button's place. Clerk's menus (account and
   * workspace) are drawn outside a modal dialog, where they could not be used: the workspace
   * switcher is in the Projects page's header there. */
  onClose?: () => void
}

const LINKS = [
  { key: 'projects', label: 'Projects', Icon: FileText, path: () => '/app' },
  { key: 'chat', label: 'Chat', Icon: MessageSquare, path: (id: string) => `/app/p/${id}` },
  { key: 'sources', label: 'Sources', Icon: Globe, path: (id: string) => `/app/p/${id}/sources` },
] as const

function ProjectSwitcher({
  project,
  current,
}: {
  project: { id: string; name: string | undefined }
  current: RailPlace['current']
}) {
  const navigate = useNavigate()
  const projects = useProjects()
  const unnamed = projects.isError ? 'This project' : 'Loading'
  const options = projects.data ?? [{ id: project.id, name: project.name ?? unnamed }]
  // Another project's chat from the chat, its sources from the sources.
  const rest = current === 'sources' ? '/sources' : ''

  return (
    <div className="relative mb-2 shrink-0">
      <select
        aria-label="Project"
        value={project.id}
        onChange={(event) => void navigate(`/app/p/${event.target.value}${rest}`)}
        className="min-h-10 w-full cursor-pointer appearance-none truncate rounded-[10px] bg-white/14 py-2 pr-9 pl-3 font-bold text-white hover:bg-white/20 pointer-coarse:min-h-11 pointer-coarse:text-base"
      >
        {options.map((option) => (
          // The list itself is drawn by the system, on its own white.
          <option key={option.id} value={option.id} className="bg-white text-ink">
            {option.name}
          </option>
        ))}
      </select>
      <ChevronDown
        aria-hidden="true"
        className="pointer-events-none absolute top-1/2 right-3 size-4 -translate-y-1/2"
      />
    </div>
  )
}

function RailLink({
  to,
  label,
  Icon,
  current,
}: {
  to: string
  label: string
  Icon: LucideIcon
  current: 'page' | 'true' | undefined
}) {
  return (
    <li>
      <Link
        to={to}
        aria-current={current}
        className={cn(
          'flex items-center gap-2.5 rounded-[9px] px-2.5 py-2 transition-colors duration-150 pointer-coarse:min-h-11',
          current ? 'bg-white font-bold text-navy' : 'hover:bg-white/14',
        )}
      >
        <Icon aria-hidden="true" className="size-[1.125rem] shrink-0" />
        {label}
      </Link>
    </li>
  )
}

export function AppRail({
  current,
  project,
  threadId,
  children,
  className,
  onClose,
}: AppRailProps) {
  const workspace = useWorkspace()
  const canSeeActivity = workspace.data?.can_manage === true
  return (
    <nav
      aria-label="Workspace"
      // On a short screen (a phone on its side) the whole rail scrolls, not only its middle.
      className={cn(
        'on-blue flex min-h-0 flex-col bg-blue px-3.5 py-5 text-white [@media(max-height:30rem)]:overflow-y-auto [@media(max-height:30rem)]:py-2',
        className,
      )}
    >
      <div className="mb-4 flex shrink-0 items-center justify-between gap-2">
        <Link
          to="/app"
          className="px-2 text-[1.0625rem] font-extrabold tracking-[-0.01em] pointer-coarse:inline-flex pointer-coarse:min-h-11 pointer-coarse:items-center"
        >
          DocIntelli
        </Link>
        {onClose && (
          <button
            type="button"
            aria-label="Close"
            // What the drawer focuses on opening.
            data-drawer-close
            onClick={onClose}
            className="grid size-10 shrink-0 place-items-center rounded-[10px] hover:bg-white/14 pointer-coarse:size-11"
          >
            <X aria-hidden="true" className="size-5" />
          </button>
        )}
      </div>

      {!onClose && (
        <div className="mb-3 shrink-0">
          <WorkspaceSwitcher />
        </div>
      )}

      {project && <ProjectSwitcher project={project} current={current} />}

      {/* Padded, so a focus ring is not clipped where this scrolls. */}
      <div className="-mx-1 min-h-0 flex-1 overflow-y-auto px-1 py-1 [@media(max-height:30rem)]:flex-none [@media(max-height:30rem)]:overflow-visible">
        <ul className="space-y-1">
          {LINKS.filter(({ key }) => project || key === 'projects').map(
            ({ key, label, Icon, path }) => (
              <RailLink
                key={key}
                to={path(project?.id ?? '')}
                label={label}
                Icon={Icon}
                // In a conversation, "Chat" is where we are but not this very page.
                current={
                  key === current ? (key === 'chat' && threadId ? 'true' : 'page') : undefined
                }
              />
            ),
          )}
          {/* Not about one project: connecting other tools, and what has been changed. */}
          <RailLink
            to="/app/tools"
            label="Connect tools"
            Icon={Plug}
            current={current === 'tools' ? 'page' : undefined}
          />
          {/* Only what the API says: nobody is offered it before it has answered. */}
          {canSeeActivity && (
            <RailLink
              to="/app/activity"
              label="Activity"
              Icon={History}
              current={current === 'activity' ? 'page' : undefined}
            />
          )}
        </ul>
        {children}
      </div>

      {!onClose && (
        <div className="mt-auto flex shrink-0 items-center px-2 pt-3 font-bold">
          <AccountButton showName />
        </div>
      )}
    </nav>
  )
}
