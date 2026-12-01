import { useMutation, useQueryClient, type UseQueryResult } from '@tanstack/react-query'
import { CircleX, Ellipsis, GitBranch, Globe, TriangleAlert } from 'lucide-react'
import { useId, useRef, useState, type KeyboardEvent, type RefObject } from 'react'
import { useApi, type Schema } from '@/api/client'
import { unwrap } from '@/api/errors'
import { Announcement, errorMessage, type Message } from '@/ui/Announcement'
import { Button } from '@/ui/Button'
import { cn } from '@/ui/cn'
import { ConfirmDialog } from '@/ui/ConfirmDialog'
import { EmptyState } from '@/ui/EmptyState'
import { formatDateTime } from '@/ui/formatDate'
import { LoadFailure, LoadingRows, StaleNote } from '@/ui/ListState'
import { ProgressBar, StatusPill } from '@/ui/StatusPill'
import { useConfirmDelete } from '@/ui/useConfirmDelete'
import { SCHEDULE_OPTIONS, type Schedule } from './schedule'
import { listedSource, sourceName, sourceState, syncErrorText } from './status'

type Source = Schema['SourceOut']

const documentCount = (n: number) => `${n} document${n === 1 ? '' : 's'}`

function details({ config, sync }: Source): string {
  const kind =
    config.type === 'url'
      ? ['Web page']
      : config.type === 'sitemap'
        ? ['Whole site', config.path_prefix]
        : [
            'Git repository',
            config.ref === 'HEAD' ? 'default branch' : config.ref,
            config.paths.join(', '),
          ]
  return [
    ...kind,
    sync.last_synced_at && `Last synced ${formatDateTime(sync.last_synced_at)}`,
    sync.next_sync_at && `Next ${formatDateTime(sync.next_sync_at)}`,
  ]
    .filter(Boolean)
    .join(' · ')
}

function SourceRow({
  source,
  canManage,
  onDelete,
}: {
  source: Source
  canManage: boolean
  onDelete: () => void
}) {
  // The result of an action is reported in its own row, where the user is looking.
  const [message, setMessage] = useState<Message | null>(null)
  // The reader's choice; until then the options are open when there is a problem to act on.
  const [chosen, setChosen] = useState<boolean | null>(null)
  const more = useRef<HTMLButtonElement>(null)
  const api = useApi()
  const client = useQueryClient()
  const nameId = useId()
  const optionsId = useId()
  // Actions and their results name the whole address: two pages can end alike.
  const name = sourceName(source)
  const listed = listedSource(source)
  const params = { path: { source_id: source.id } }
  const { sync, documents } = source
  const syncing = sync.status === 'queued' || sync.status === 'running'
  const state = sourceState(source)
  const open = canManage && (chosen ?? !!sync.error)
  const Icon = source.type === 'git' ? GitBranch : Globe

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
    onError: (error) => setMessage(errorMessage(error, `Couldn't change the schedule of ${name}`)),
  })

  const onKeyDown = (event: KeyboardEvent) => {
    if (event.key !== 'Escape' || !open) return
    event.preventDefault()
    setChosen(false)
    more.current?.focus()
  }

  const skipped = sync.stats.skipped_quota
  const failed = sync.status === 'failed'
  const ErrorIcon = failed ? CircleX : TriangleAlert

  return (
    <li
      aria-labelledby={nameId}
      onKeyDown={onKeyDown}
      className="border-t border-faint px-4 py-4 first:border-t-0 sm:px-4.5"
    >
      <div className="grid grid-cols-[2.5rem_minmax(0,1fr)_auto] items-center gap-x-4 gap-y-2 @2xl:grid-cols-[2.5rem_minmax(0,1fr)_8rem_11rem_auto]">
        <div
          aria-hidden="true"
          className="col-start-1 row-start-1 grid size-10 place-items-center self-start rounded-[11px] bg-wash text-blue @2xl:self-center"
        >
          <Icon className="size-[1.125rem]" />
        </div>
        <div className="col-start-2 row-start-1 min-w-0">
          <p id={nameId} title={listed.title} className="font-bold wrap-anywhere">
            {listed.name}
          </p>
          <p className="text-[0.78rem] text-muted wrap-anywhere">{details(source)}</p>
        </div>
        <div className="col-start-2 row-start-2 min-w-0 @2xl:col-start-3 @2xl:row-start-1">
          <StatusPill tone={state.tone}>{state.label}</StatusPill>
          {state.progress && <ProgressBar label={`Reading ${name}`} {...state.progress} />}
        </div>
        <div className="col-start-2 row-start-3 text-[0.78rem] text-muted @2xl:col-start-4 @2xl:row-start-1">
          <p>
            {documents.total
              ? `${documents.ready} of ${documentCount(documents.total)} ready`
              : 'No documents'}
          </p>
          {documents.working > 0 && <p>{documents.working} in progress</p>}
          {documents.failed > 0 && <p className="text-danger">{documents.failed} failed</p>}
        </div>
        {canManage && (
          <button
            ref={more}
            type="button"
            aria-label={`More for ${name}`}
            aria-expanded={open}
            aria-controls={open ? optionsId : undefined}
            onClick={() => setChosen(!open)}
            className="col-start-3 row-start-1 grid size-9 place-items-center self-start rounded-[10px] text-muted hover:bg-page hover:text-ink aria-expanded:bg-wash aria-expanded:text-navy @2xl:col-start-5 @2xl:self-center pointer-coarse:size-11"
          >
            <Ellipsis aria-hidden="true" className="size-5" />
          </button>
        )}
      </div>

      {skipped > 0 && (
        <p className="mt-2 text-[0.78rem] text-warn @2xl:pl-14">
          {skipped} skipped: the project is at its document limit
        </p>
      )}
      {sync.error && (
        <p
          className={cn(
            'mt-2 flex items-start gap-1.5 text-[0.78rem] @2xl:pl-14',
            failed ? 'text-danger' : 'text-warn',
          )}
        >
          <ErrorIcon aria-hidden="true" className="mt-0.5 size-3.5 shrink-0" />
          <span className="min-w-0 wrap-anywhere">
            {syncErrorText(sync.error.code, sync.error.message)}
          </span>
        </p>
      )}

      {open && (
        <div
          id={optionsId}
          role="group"
          aria-label={`Options for ${name}`}
          className="mt-3 flex flex-wrap items-center gap-2 rounded-xl bg-page px-3 py-2.5"
        >
          <label className="mr-auto flex items-center gap-2 font-bold">
            Schedule
            <select
              aria-label={`Schedule for ${name}`}
              value={reschedule.isPending ? reschedule.variables : sync.schedule}
              onChange={(event) => reschedule.mutate(event.target.value as Schedule)}
              className="control w-auto py-1 font-normal"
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
      )}
      <Announcement message={message} />
    </li>
  )
}

export type SourceTableProps = {
  projectId: string
  query: UseQueryResult<Source[]>
  /** Members read the list; they cannot sync, reschedule, delete or add. */
  canManage: boolean
  /** Known not to be allowed (the project has answered), as opposed to not known yet. */
  isMember: boolean
  /** Takes the user to the add form. */
  onAdd: () => void
  /** Where focus goes after a delete. */
  headingRef: RefObject<HTMLElement | null>
}

/** The project's sources, with their sync state and actions. */
export function SourceTable({
  projectId,
  query,
  canManage,
  isMember,
  onAdd,
  headingRef,
}: SourceTableProps) {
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
    <div>
      <Announcement message={message} />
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
        <ul aria-label="Sources" className="card @container">
          {query.data.map((source) => (
            <SourceRow
              key={source.id}
              source={source}
              canManage={canManage}
              onDelete={() => removal.ask(source)}
            />
          ))}
        </ul>
      ) : (
        <EmptyState
          title="No sources yet"
          action={
            canManage && (
              <Button type="button" variant="secondary" onClick={onAdd}>
                Add the first source
              </Button>
            )
          }
        >
          {canManage
            ? 'A source is a web page, a whole site or a Git repository that is read again on its schedule. You can also upload a file.'
            : isMember
              ? 'An admin has to add one. A source is a web page, a whole site or a Git repository.'
              : 'A source is a web page, a whole site or a Git repository.'}
        </EmptyState>
      )}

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
    </div>
  )
}
