import { useMutation, useQueryClient, type UseQueryResult } from '@tanstack/react-query'
import { CircleX, TriangleAlert } from 'lucide-react'
import { useId, useState, type RefObject } from 'react'
import { useApi, type Schema } from '@/api/client'
import { unwrap } from '@/api/errors'
import { Announcement, errorMessage, type Message } from '@/ui/Announcement'
import { Button } from '@/ui/Button'
import { cn } from '@/ui/cn'
import { ConfirmDialog } from '@/ui/ConfirmDialog'
import { EmptyState } from '@/ui/EmptyState'
import { formatDateTime } from '@/ui/formatDate'
import { LoadFailure, LoadingRows, StaleNote } from '@/ui/ListState'
import { useConfirmDelete } from '@/ui/useConfirmDelete'
import { SCHEDULE_OPTIONS, type Schedule } from './schedule'
import { listedSource, sourceName, syncErrorText, syncStatusText } from './status'

type Source = Schema['SourceOut']

const documentCount = (n: number) => `${n} document${n === 1 ? '' : 's'}`

function details({ config }: Source): string {
  if (config.type === 'url') return 'Web page'
  if (config.type === 'sitemap') {
    return ['Sitemap', config.path_prefix].filter(Boolean).join(' · ')
  }
  return ['Git', config.ref === 'HEAD' ? 'default branch' : config.ref, config.paths.join(', ')]
    .filter(Boolean)
    .join(' · ')
}

function counts({ documents, sync }: Source): string {
  return [
    documents.total
      ? `${documents.ready} of ${documentCount(documents.total)} ready`
      : 'No documents',
    documents.working && `${documents.working} in progress`,
    documents.failed && `${documents.failed} failed`,
    sync.last_synced_at && `Last synced ${formatDateTime(sync.last_synced_at)}`,
    sync.next_sync_at && `Next ${formatDateTime(sync.next_sync_at)}`,
  ]
    .filter(Boolean)
    .join(' · ')
}

function SourceRow({ source, onDelete }: { source: Source; onDelete: () => void }) {
  // The result of an action is reported in its own row, where the user is looking.
  const [message, setMessage] = useState<Message | null>(null)
  const api = useApi()
  const client = useQueryClient()
  const nameId = useId()
  // Actions and their results name the whole address: two pages can end alike.
  const name = sourceName(source)
  const listed = listedSource(source)
  const params = { path: { source_id: source.id } }
  const { sync } = source
  const syncing = sync.status === 'queued' || sync.status === 'running'

  const updated = (changed: Source) => {
    client.setQueryData<Source[]>(['sources', source.project_id], (list) =>
      list?.map((item) => (item.id === changed.id ? changed : item)),
    )
    void client.invalidateQueries({ queryKey: ['sources', source.project_id] })
    void client.invalidateQueries({ queryKey: ['documents', source.project_id] })
  }

  const start = useMutation({
    mutationFn: () => unwrap(api.POST('/api/sources/{source_id}/sync', { params })),
    onMutate: () => setMessage(null),
    onSuccess: (changed) => {
      updated(changed)
      setMessage({ tone: 'info', title: `Sync started for ${name}` })
    },
    onError: (error) => setMessage(errorMessage(error, `Couldn't sync ${name}`)),
  })

  const reschedule = useMutation({
    mutationFn: (schedule: Schedule) =>
      unwrap(api.PATCH('/api/sources/{source_id}', { params, body: { schedule } })),
    onMutate: () => setMessage(null),
    onSuccess: (changed) => {
      updated(changed)
      setMessage({ tone: 'info', title: `Schedule saved for ${name}` })
    },
    onError: (error) =>
      setMessage(errorMessage(error, `Couldn't change the schedule of ${name}`)),
  })

  const skipped = sync.stats.skipped_quota
  const failed = sync.status === 'failed'
  const ErrorIcon = failed ? CircleX : TriangleAlert

  return (
    <li aria-labelledby={nameId} className="border-b py-4">
      <div className="flex items-baseline justify-between gap-4">
        <p id={nameId} title={listed.title} className="min-w-0 font-semibold wrap-anywhere">
          {listed.name}
        </p>
        <p className={cn('shrink-0 text-sm font-semibold', failed && 'text-danger')}>
          {syncStatusText(source)}
        </p>
      </div>
      <p className="text-sm text-muted wrap-anywhere">{details(source)}</p>
      <p className="text-sm text-muted">{counts(source)}</p>
      {skipped > 0 && (
        <p className="mt-1 text-sm text-warn">
          {skipped} skipped: the project is at its document limit
        </p>
      )}
      {sync.error && (
        <p
          className={cn('mt-1 flex items-start gap-1.5 text-sm', failed ? 'text-danger' : 'text-warn')}
        >
          <ErrorIcon aria-hidden="true" className="mt-0.5 size-4 shrink-0" />
          <span className="min-w-0 wrap-anywhere">
            {syncErrorText(sync.error.code, sync.error.message)}
          </span>
        </p>
      )}
      <div className="mt-3 flex flex-wrap items-center gap-2">
        <label className="mr-auto flex items-center gap-2 text-sm">
          Schedule
          <select
            aria-label={`Schedule for ${name}`}
            value={reschedule.isPending ? reschedule.variables : sync.schedule}
            onChange={(event) => reschedule.mutate(event.target.value as Schedule)}
            className="control w-auto py-1"
          >
            {SCHEDULE_OPTIONS}
          </select>
        </label>
        <Button
          type="button"
          variant="secondary"
          aria-label={`Sync now: ${name}`}
          busy={start.isPending}
          disabled={syncing}
          onClick={() => start.mutate()}
        >
          Sync now
        </Button>
        <Button
          type="button"
          variant="quiet"
          aria-label={`Delete ${name}`}
          onClick={onDelete}
          className="px-3 text-danger"
        >
          Delete
        </Button>
      </div>
      <Announcement message={message} />
    </li>
  )
}

export type SourceTableProps = {
  projectId: string
  query: UseQueryResult<Source[]>
  /** Takes the user to the add form. */
  onAdd: () => void
  /** Where focus goes after a delete. */
  headingRef: RefObject<HTMLElement | null>
}

/** The project's sources, with their sync state and actions. */
export function SourceTable({ projectId, query, onAdd, headingRef }: SourceTableProps) {
  const api = useApi()
  const client = useQueryClient()
  const [message, setMessage] = useState<Message | null>(null)

  const removal = useConfirmDelete<Source>({
    remove: async (source) => {
      setMessage(null)
      await unwrap(
        api.DELETE('/api/sources/{source_id}', { params: { path: { source_id: source.id } } }),
      )
    },
    onDeleted: (source) => {
      client.setQueryData<Source[]>(['sources', projectId], (list) =>
        list?.filter((item) => item.id !== source.id),
      )
      void client.invalidateQueries({ queryKey: ['sources', projectId] })
      void client.invalidateQueries({ queryKey: ['documents', projectId] })
      setMessage({ tone: 'info', title: `Deleted ${sourceName(source)}` })
    },
    onLateError: (source, error) =>
      setMessage(errorMessage(error, `Couldn't delete ${sourceName(source)}`)),
    returnFocus: headingRef,
  })
  const target = removal.target

  return (
    <>
      <Announcement message={message} />
      <div className="mt-4">
        <StaleNote stale={query.isError && query.data !== undefined} />
        {query.isPending ? (
          <LoadingRows label="Loading sources" />
        ) : !query.data ? (
          <LoadFailure
            error={query.error}
            retrying={query.isFetching}
            onRetry={() => void query.refetch()}
          />
        ) : query.data.length ? (
          <ul aria-label="Sources" className="border-t-2 border-ink">
            {query.data.map((source) => (
              <SourceRow key={source.id} source={source} onDelete={() => removal.ask(source)} />
            ))}
          </ul>
        ) : (
          <EmptyState
            title="No sources yet"
            action={
              <Button type="button" variant="secondary" onClick={onAdd}>
                Add the first source
              </Button>
            }
          >
            A source is a web page, a sitemap or a Git repository that is read again on its
            schedule. You can also upload a file.
          </EmptyState>
        )}
      </div>

      <ConfirmDialog
        open={target !== null}
        title={`Delete ${target ? sourceName(target) : ''}?`}
        confirmLabel="Delete source"
        busy={removal.busy}
        error={removal.error}
        onConfirm={() => void removal.confirm()}
        onClose={removal.close}
      >
        <p>
          This deletes the source and every document it brought in (
          {documentCount(target?.documents.total ?? 0)}). Answers will no longer use them.
        </p>
      </ConfirmDialog>
    </>
  )
}
