import { useMutation, useQueryClient, type InfiniteData } from '@tanstack/react-query'
import { useEffect, useId, useRef, useState, type FormEvent } from 'react'
import { useApi, type Schema } from '@/api/client'
import { unwrap } from '@/api/errors'
import { Announcement, errorMessage, type Message } from '@/ui/Announcement'
import { Button } from '@/ui/Button'

export type FeedbackProps = {
  threadId: string
  messageId: string
  feedback: Schema['FeedbackOut'] | null
}

const choice =
  'min-h-8 rounded-lg border px-3 text-[0.78rem] font-bold transition-colors duration-150 hover:bg-page aria-pressed:border-blue aria-pressed:bg-wash aria-pressed:text-navy pointer-coarse:min-h-11 pointer-coarse:min-w-11'

/** "Was this helpful?" for a stored answer: yes or no, with an optional comment on no. */
export function Feedback({ threadId, messageId, feedback }: FeedbackProps) {
  const api = useApi()
  const client = useQueryClient()
  const labelId = useId()
  const commentId = useId()
  // The comment being written, or null while the box is closed.
  const [draft, setDraft] = useState<string | null>(null)
  const [message, setMessage] = useState<Message | null>(null)
  const box = useRef<HTMLTextAreaElement>(null)
  const edit = useRef<HTMLButtonElement>(null)
  const returnToEdit = useRef(false)
  const open = draft !== null
  const rating = feedback?.rating ?? null

  useEffect(() => {
    if (open) box.current?.focus()
    else if (returnToEdit.current) {
      returnToEdit.current = false
      edit.current?.focus()
    }
  }, [open])

  const save = useMutation({
    mutationFn: async (body: Schema['FeedbackIn'] | null) => {
      const params = { path: { message_id: messageId } }
      if (body) return unwrap(api.PUT('/api/messages/{message_id}/feedback', { params, body }))
      await unwrap(api.DELETE('/api/messages/{message_id}/feedback', { params }))
      return null
    },
    onMutate: () => setMessage(null),
    onSuccess: (saved) => {
      client.setQueryData<InfiniteData<Schema['MessagePage']>>(
        ['messages', threadId],
        (data) =>
          data && {
            ...data,
            pages: data.pages.map((page) => ({
              ...page,
              items: page.items.map((m) => (m.id === messageId ? { ...m, feedback: saved } : m)),
            })),
          },
      )
    },
    onError: (error) => setMessage(errorMessage(error)),
  })

  const rate = (value: 'up' | 'down') => {
    if (save.isPending) return
    setDraft(null)
    if (rating === value) save.mutate(null)
    else {
      save.mutate({ rating: value }, { onSuccess: () => value === 'down' && setDraft('') })
    }
  }

  const submit = (event: FormEvent) => {
    event.preventDefault()
    if (save.isPending || draft === null) return
    save.mutate(
      { rating: 'down', comment: draft.trim() || null },
      {
        onSuccess: () => {
          returnToEdit.current = true
          setDraft(null)
          setMessage({ tone: 'info', title: 'Comment saved' })
        },
      },
    )
  }

  return (
    <>
      <div role="group" aria-labelledby={labelId} className="flex flex-wrap items-center gap-2">
        <span id={labelId} className="text-[0.78rem] text-muted">
          Was this helpful?
        </span>
        <button
          type="button"
          aria-pressed={rating === 'up'}
          onClick={() => rate('up')}
          className={choice}
        >
          Yes
        </button>
        <button
          type="button"
          aria-pressed={rating === 'down'}
          onClick={() => rate('down')}
          className={choice}
        >
          No
        </button>
      </div>
      {rating === 'down' && !open && (
        <button
          ref={edit}
          type="button"
          onClick={() => {
            setMessage(null)
            setDraft(feedback?.comment ?? '')
          }}
          className="min-h-8 text-[0.78rem] font-bold text-blue underline pointer-coarse:min-h-11"
        >
          {feedback?.comment ? 'Edit comment' : 'Add a comment'}
        </button>
      )}
      {open && (
        <form onSubmit={submit} className="mt-1 flex basis-full flex-col items-start gap-2">
          <label htmlFor={commentId} className="font-bold">
            What was wrong? (optional)
          </label>
          <textarea
            ref={box}
            id={commentId}
            rows={3}
            maxLength={1000}
            value={draft}
            onChange={(event) => setDraft(event.target.value)}
            className="control"
          />
          <Button type="submit" variant="secondary" busy={save.isPending}>
            Save comment
          </Button>
        </form>
      )}
      <div className="basis-full empty:hidden">
        <Announcement message={message} />
      </div>
    </>
  )
}
