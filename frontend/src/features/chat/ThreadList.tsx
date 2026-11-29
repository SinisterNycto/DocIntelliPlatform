import { useMutation, useQueryClient, type InfiniteData } from '@tanstack/react-query'
import { Pencil, Plus, Trash2 } from 'lucide-react'
import { useEffect, useRef, useState, type FormEvent } from 'react'
import { Link, useNavigate } from 'react-router-dom'
import { useApi, type Schema } from '@/api/client'
import { unwrap } from '@/api/errors'
import { useThreads } from '@/api/queries'
import { Announcement, errorMessage, type Message } from '@/ui/Announcement'
import { Button } from '@/ui/Button'
import { ConfirmDialog } from '@/ui/ConfirmDialog'
import { LoadFailure } from '@/ui/ListState'
import { Skeleton } from '@/ui/Skeleton'
import { useConfirmDelete } from '@/ui/useConfirmDelete'

type Thread = Schema['ThreadOut']
type Pages = InfiniteData<Schema['ThreadPage']>

/** Changes the cached pages now; the list is read again after. */
function useEditThreads(projectId: string) {
  const client = useQueryClient()
  return (edit: (items: Thread[]) => Thread[]) => {
    const queryKey = ['threads', projectId]
    client.setQueryData<Pages>(
      queryKey,
      (data) =>
        data && {
          ...data,
          pages: data.pages.map((page) => ({
            ...page,
            items: edit(page.items),
          })),
        },
    )
    void client.invalidateQueries({ queryKey })
  }
}

// The list lives on the blue rail.
const iconButton =
  'grid size-7 shrink-0 place-items-center rounded-lg hover:bg-white/20 pointer-coarse:size-11'

function RenameForm({ thread, onClose }: { thread: Thread; onClose: () => void }) {
  const api = useApi()
  const editThreads = useEditThreads(thread.project_id)
  const [title, setTitle] = useState(thread.title)
  const input = useRef<HTMLInputElement>(null)
  const rename = useMutation({
    mutationFn: (next: string) =>
      unwrap(
        api.PATCH('/api/threads/{thread_id}', {
          params: { path: { thread_id: thread.id } },
          body: { title: next },
        }),
      ),
    onSuccess: (renamed) =>
      editThreads((items) => items.map((t) => (t.id === renamed.id ? renamed : t))),
  })

  useEffect(() => {
    input.current?.focus()
    input.current?.select()
  }, [])

  const submit = (event: FormEvent) => {
    event.preventDefault()
    if (rename.isPending) return
    const next = title.trim()
    if (!next || next === thread.title) onClose()
    else rename.mutate(next, { onSuccess: onClose })
  }

  return (
    <form
      onSubmit={submit}
      onKeyDown={(event) => {
        if (event.key !== 'Escape') return
        // Leaves the rename only, not a drawer the list may be in.
        event.preventDefault()
        onClose()
      }}
      className="py-1"
    >
      <input
        ref={input}
        aria-label="Conversation name"
        maxLength={100}
        autoComplete="off"
        value={title}
        onChange={(event) => setTitle(event.target.value)}
        className="control"
      />
      <div className="mt-1.5 flex gap-1.5">
        <Button type="submit" variant="secondary" busy={rename.isPending}>
          Save
        </Button>
        <Button
          type="button"
          variant="quiet"
          onClick={onClose}
          className="text-white enabled:hover:bg-white/14 enabled:active:bg-white/20"
        >
          Cancel
        </Button>
      </div>
      <Announcement message={rename.error ? errorMessage(rename.error) : null} />
    </form>
  )
}

function ThreadRow({
  thread,
  current,
  onDelete,
}: {
  thread: Thread
  current: boolean
  onDelete: () => void
}) {
  const [editing, setEditing] = useState(false)
  const renameButton = useRef<HTMLButtonElement>(null)
  const returnFocus = useRef(false)

  useEffect(() => {
    if (!editing && returnFocus.current) {
      returnFocus.current = false
      renameButton.current?.focus()
    }
  }, [editing])

  if (editing) {
    return (
      <li>
        <RenameForm
          thread={thread}
          onClose={() => {
            returnFocus.current = true
            setEditing(false)
          }}
        />
      </li>
    )
  }

  // Shown on the open thread, on hover, on focus and on touch screens; always reachable by
  // keyboard. While hidden they take no width, so the title has it.
  const reveal = current
    ? ''
    : 'pointer-fine:w-0 pointer-fine:overflow-hidden pointer-fine:opacity-0 pointer-fine:group-focus-within:w-7 pointer-fine:group-focus-within:opacity-100 pointer-fine:group-hover:w-7 pointer-fine:group-hover:opacity-100'

  return (
    <li
      className={`group flex items-center rounded-[9px] transition-colors duration-150 ${current ? 'bg-white/14' : 'hover:bg-white/10'}`}
    >
      <Link
        to={`/app/p/${thread.project_id}/t/${thread.id}`}
        aria-current={current ? 'page' : undefined}
        title={thread.title}
        className="min-w-0 flex-1 truncate rounded-[9px] py-2 pr-1 pl-2.5 pointer-coarse:py-3"
      >
        {thread.title}
      </Link>
      <button
        ref={renameButton}
        type="button"
        aria-label={`Rename ${thread.title}`}
        onClick={() => setEditing(true)}
        className={`${iconButton} ${reveal}`}
      >
        <Pencil aria-hidden="true" className="size-4" />
      </button>
      <button
        type="button"
        aria-label={`Delete ${thread.title}`}
        onClick={onDelete}
        className={`${iconButton} ${reveal}`}
      >
        <Trash2 aria-hidden="true" className="size-4" />
      </button>
    </li>
  )
}

export function ThreadList({
  projectId,
  activeId,
}: {
  projectId: string
  activeId: string | null
}) {
  const api = useApi()
  const navigate = useNavigate()
  const threads = useThreads(projectId)
  const editThreads = useEditThreads(projectId)
  const heading = useRef<HTMLHeadingElement>(null)
  const [message, setMessage] = useState<Message | null>(null)
  // The open thread when a delete finishes, not when it was asked for.
  const active = useRef(activeId)
  useEffect(() => {
    active.current = activeId
  }, [activeId])

  const removal = useConfirmDelete<Thread>({
    remove: async (thread) => {
      setMessage(null)
      await unwrap(
        api.DELETE('/api/threads/{thread_id}', {
          params: { path: { thread_id: thread.id } },
        }),
      )
    },
    onDeleted: (thread) => {
      if (active.current === thread.id) void navigate(`/app/p/${projectId}`, { replace: true })
      editThreads((items) => items.filter((t) => t.id !== thread.id))
      setMessage({ tone: 'info', title: `Deleted ${thread.title}` })
    },
    onLateError: (thread, error) =>
      setMessage(errorMessage(error, `Couldn't delete ${thread.title}`)),
    returnFocus: heading,
  })

  return (
    <section aria-labelledby="conversations-heading" className="mt-3.5">
      <div className="flex items-center justify-between gap-2 pl-2.5">
        <h2
          id="conversations-heading"
          ref={heading}
          tabIndex={-1}
          className="text-xs font-bold text-pale"
        >
          Conversations
        </h2>
        <Link
          to={`/app/p/${projectId}`}
          aria-label="New chat"
          title="New chat"
          className={iconButton}
        >
          <Plus aria-hidden="true" className="size-4" />
        </Link>
      </div>
      <Announcement message={message} />

      <div className="mt-0.5">
        {threads.isPending ? (
          <div role="status" className="space-y-2.5 px-2.5 py-2">
            <span className="sr-only">Loading conversations</span>
            <Skeleton className="w-3/4 bg-white/20" />
            <Skeleton className="w-1/2 bg-white/20" />
          </div>
        ) : !threads.data ? (
          <LoadFailure
            error={threads.error}
            retrying={threads.isFetching}
            onRetry={() => void threads.refetch()}
          />
        ) : threads.data.length === 0 ? (
          <p className="px-2.5 py-1 text-[0.78rem] text-pale">Your first question starts one.</p>
        ) : (
          <ul aria-label="Conversations" className="space-y-0.5">
            {threads.data.map((thread) => (
              <ThreadRow
                key={thread.id}
                thread={thread}
                current={thread.id === activeId}
                onDelete={() => removal.ask(thread)}
              />
            ))}
          </ul>
        )}
        <div role="alert">
          {threads.isFetchNextPageError && (
            <p className="px-2.5 py-1 text-[0.78rem] font-bold text-highlight">
              Couldn't load older conversations.
            </p>
          )}
        </div>
        {threads.hasNextPage && (
          <Button
            type="button"
            variant="quiet"
            busy={threads.isFetchingNextPage}
            onClick={() => void threads.fetchNextPage()}
            className="justify-start px-2.5 text-white enabled:hover:bg-white/14 enabled:active:bg-white/20"
          >
            Load older conversations
          </Button>
        )}
      </div>

      <ConfirmDialog
        open={removal.target !== null}
        title={`Delete ${removal.target?.title ?? ''}?`}
        confirmLabel="Delete conversation"
        busy={removal.busy}
        error={removal.error}
        onConfirm={() => void removal.confirm()}
        onClose={removal.close}
      >
        <p>This removes the conversation and its answers. It cannot be undone.</p>
      </ConfirmDialog>
    </section>
  )
}
