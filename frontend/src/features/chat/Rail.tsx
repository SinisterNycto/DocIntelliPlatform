// The left column of the workspace: project, threads, and what the answers can draw on.
import type { UseQueryResult } from '@tanstack/react-query'
import { X } from 'lucide-react'
import { Link, useNavigate } from 'react-router-dom'
import type { Schema } from '@/api/client'
import { useProjects } from '@/api/queries'
import { AccountButton } from '@/auth/provider'
import { listedSource, statusText, syncStatusText } from '@/features/sources/status'
import { Button } from '@/ui/Button'
import { cn } from '@/ui/cn'
import { ThreadList } from './ThreadList'

type Source = Schema['SourceOut']
type Doc = Schema['DocumentOut']

// More than this and the rail stops being a summary.
const SHOWN = 8

const TYPE = { url: 'Web page', sitemap: 'Sitemap', git: 'Git' }

function sourceState(source: Source): string {
  const { sync, documents } = source
  if (sync.status === 'queued' || sync.status === 'running') return syncStatusText(source)
  if (documents.working > 0) return `Reading ${documents.ready} of ${documents.total}`
  if (sync.status === 'failed' || (documents.total > 0 && documents.failed === documents.total)) {
    return 'Failed'
  }
  return documents.total === 0 ? 'Empty' : 'Ready'
}

function rows(sources: Source[], documents: Doc[]) {
  return [
    ...sources.map((source) => ({
      id: source.id,
      ...listedSource(source),
      kind: `${TYPE[source.type]} · ${source.documents.total} ${source.documents.total === 1 ? 'document' : 'documents'}`,
      state: sourceState(source),
    })),
    // A document that came from a source is covered by the source's row.
    ...documents
      .filter((doc) => !doc.source_id)
      .map((doc) => ({
        id: doc.id,
        name: doc.title || doc.filename,
        title: undefined,
        kind: 'Upload',
        state: statusText(doc),
      })),
  ]
}

export type RailProps = {
  projectId: string
  projectName: string | undefined
  threadId: string | null
  // Read by the page, so one place decides when they are polled.
  sources: UseQueryResult<Source[]>
  documents: UseQueryResult<Doc[]>
  className?: string
  /** In a drawer: a Close button takes the account button's place. Clerk's menu is drawn
   * outside a modal dialog, where it could not be used. */
  onClose?: () => void
}

export function Rail({
  projectId,
  projectName,
  threadId,
  sources,
  documents,
  className,
  onClose,
}: RailProps) {
  const navigate = useNavigate()
  const projects = useProjects()
  const list = rows(sources.data ?? [], documents.data ?? [])
  const unnamed = projects.isError ? 'This project' : 'Loading'
  const options = projects.data ?? [{ id: projectId, name: projectName ?? unnamed }]
  const sourcesPage = `/app/p/${projectId}/sources`

  return (
    <nav aria-label="Workspace" className={cn('flex min-h-0 flex-col bg-tint', className)}>
      <div className="flex items-center justify-between gap-2 px-5 pt-4">
        <Link
          to="/app"
          className="text-lg font-bold text-ink no-underline pointer-coarse:inline-flex pointer-coarse:min-h-11 pointer-coarse:items-center"
        >
          DocIntelli
        </Link>
        {onClose ? (
          <Button
            type="button"
            variant="quiet"
            aria-label="Close"
            // What the drawer focuses on opening.
            data-drawer-close
            onClick={onClose}
            className="-mr-2 w-10 shrink-0 px-0 text-muted pointer-coarse:w-11"
          >
            <X aria-hidden="true" className="size-5" />
          </Button>
        ) : (
          <AccountButton />
        )}
      </div>
      <div className="px-5 pt-3">
        <select
          aria-label="Project"
          value={projectId}
          onChange={(event) => void navigate(`/app/p/${event.target.value}`)}
          className="control font-semibold"
        >
          {options.map((project) => (
            <option key={project.id} value={project.id}>
              {project.name}
            </option>
          ))}
        </select>
      </div>

      <div className="min-h-0 flex-1 overflow-y-auto px-5 py-4">
        <ThreadList projectId={projectId} activeId={threadId} />

        <section aria-labelledby="sources-heading" className="mt-6">
          <h2 id="sources-heading" className="font-semibold">
            Sources
          </h2>
          {list.length > 0 ? (
            <ul aria-label="Sources">
              {list.slice(0, SHOWN).map((row) => (
                <li
                  key={row.id}
                  className="grid grid-cols-[minmax(0,1fr)_auto] gap-x-3 border-b py-2"
                >
                  <span className="truncate font-semibold" title={row.title ?? row.name}>
                    {row.name}
                  </span>
                  <span className="row-span-2 self-center text-xs">{row.state}</span>
                  <span className="text-xs text-muted">{row.kind}</span>
                </li>
              ))}
            </ul>
          ) : (
            <p className="py-1 text-sm text-muted">
              {sources.isError || documents.isError
                ? "Couldn't load the sources."
                : sources.isPending || documents.isPending
                  ? 'Loading'
                  : 'Nothing added yet.'}
            </p>
          )}
          {list.length > SHOWN && (
            <Link to={sourcesPage} className="mt-2 inline-block text-blue underline">
              {list.length - SHOWN} more
            </Link>
          )}
        </section>
      </div>

      <div className="px-5 pb-5">
        <Link
          to={sourcesPage}
          className="flex min-h-10 items-center justify-center rounded-md border bg-white font-semibold text-ink no-underline hover:bg-line pointer-coarse:min-h-11"
        >
          Add a source
        </Link>
      </div>
    </nav>
  )
}
