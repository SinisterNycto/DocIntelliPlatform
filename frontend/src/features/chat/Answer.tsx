// One question and its answer, from props alone: no API, no Clerk. The public replay on the
// landing page renders it too.
import { LoaderCircle } from 'lucide-react'
import { useId, type ReactNode } from 'react'
import type { Schema } from '@/api/client'
import { AnswerText } from '@/features/evidence/AnswerText'
import { ExhibitList } from '@/features/evidence/ExhibitList'
import { exhibitAddress, exhibitTitle } from '@/features/evidence/exhibitTitle'
import { Button } from '@/ui/Button'
import { Notice } from '@/ui/Notice'
import type { AnswerState } from './turn'

export type AnswerProps = {
  /** Empty when the question is not known (it is on an older page). */
  question: string
  state: AnswerState
  content: string
  citations: Schema['CitationOut'][]
  /** What retrieval returned, shown until the first words arrive; then for their sections. */
  passagesFound: (Pick<Schema['PassageOut'], 'n' | 'label' | 'page'> &
    Partial<Pick<Schema['PassageOut'], 'chunk_id' | 'heading_path'>>)[]
  error: { message: string } | null
  active: number | null
  onOpen: (n: number) => void
  /** Offers "Ask again" for a failed or interrupted answer. */
  onRetry?: () => void
  /** Shown beside the state line, outside the live region. */
  footer?: ReactNode
  /** False for an answer that plays by itself: a screen reader is not told about it. */
  announce?: boolean
}

function Working({ children }: { children: ReactNode }) {
  return (
    <p className="flex items-center gap-2 text-muted">
      <LoaderCircle aria-hidden="true" className="size-4 shrink-0 animate-spin" />
      {children}
    </p>
  )
}

function Found({ passages }: { passages: AnswerProps['passagesFound'] }) {
  if (passages.length === 0) return <Working>Searching your documents</Working>
  return (
    <>
      <ul aria-label="Passages found" className="mt-2 mb-3 border-t text-sm text-muted">
        {passages.map(({ n, label, page }) => (
          <li
            key={n}
            title={exhibitAddress(label, page)}
            className="border-b px-2 py-1.5 wrap-anywhere"
          >
            {exhibitTitle(label, page)}
            {page ? ` · p. ${page}` : null}
          </li>
        ))}
      </ul>
      <Working>Writing the answer</Working>
    </>
  )
}

function stateLine(state: AnswerState, exhibits: number): string {
  if (state === 'grounded') {
    return `Grounded · ${exhibits} ${exhibits === 1 ? 'exhibit' : 'exhibits'}`
  }
  if (state === 'refused') return 'Refused'
  if (state === 'uncited') return 'Not cited'
  if (state === 'no-documents') return 'No documents to read'
  return ''
}

export function Answer({
  question,
  state,
  content,
  citations,
  passagesFound,
  error,
  active,
  onOpen,
  onRetry,
  footer,
  announce = true,
}: AnswerProps) {
  const id = useId()
  const running = state === 'waiting' || state === 'streaming'
  const line = stateLine(state, citations.length)
  const found = state === 'waiting' ? passagesFound.length : 0
  const askAgain = onRetry && (
    <Button type="button" variant="secondary" onClick={onRetry}>
      Ask again
    </Button>
  )

  return (
    <article aria-labelledby={question ? id : undefined}>
      {question && (
        <h2
          id={id}
          className="mb-3 text-xl leading-snug font-semibold whitespace-pre-wrap wrap-anywhere"
        >
          {question}
        </h2>
      )}
      {/* Not inside the busy region below, which may hold back what it announces until the
          answer ends. Mounted empty: only changes inside a live region are announced. */}
      <div role={announce ? 'status' : undefined}>
        {found > 0 && (
          <p className="font-semibold">
            Found {found} {found === 1 ? 'passage' : 'passages'}
          </p>
        )}
      </div>
      {/* Mounted from the first moment, for the same reason. */}
      <div aria-live={announce ? 'polite' : undefined} aria-busy={announce ? running : undefined}>
        {state === 'waiting' && <Found passages={passagesFound} />}
        {content && (
          <AnswerText content={content} citations={citations} active={active} onOpen={onOpen} />
        )}
        {state === 'refused' && (
          <div className="mt-5 border-t-2 border-ink">
            <p className="border-b px-2 py-2 font-semibold">
              No exhibit: the documents don't contain this
            </p>
          </div>
        )}
        {state === 'uncited' && (
          <div className="mt-4">
            <Notice silent tone="warn" title="No passage was cited">
              Check this answer against your documents before relying on it.
            </Notice>
          </div>
        )}
        {state === 'error' && (
          <div className="mt-4">
            <Notice
              silent
              tone="error"
              title={error?.message ?? 'The answer failed.'}
              action={askAgain}
            />
          </div>
        )}
        {state === 'incomplete' && (
          <div className="mt-4">
            <Notice silent tone="warn" title="Stopped before finishing" action={askAgain} />
          </div>
        )}
        {citations.length > 0 && (
          <div className="mt-5">
            <ExhibitList
              citations={citations}
              passages={passagesFound}
              active={active}
              onOpen={onOpen}
            />
          </div>
        )}
      </div>
      {(line || footer) && (
        <div className="mt-2 flex flex-wrap items-center gap-x-4 gap-y-1 text-sm">
          {line && <p className="text-muted">{line}</p>}
          {footer}
        </div>
      )}
    </article>
  )
}
