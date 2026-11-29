// One question and its answer, from props alone: no API, no Clerk.
import { Info, LoaderCircle } from 'lucide-react'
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
  /** Shown under the answer, outside the live region. */
  footer?: ReactNode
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
      <ul
        aria-label="Passages found"
        className="mt-2 mb-3 divide-y divide-faint rounded-xl bg-page px-3 text-[0.78rem] text-muted"
      >
        {passages.map(({ n, label, page }) => (
          <li key={n} title={exhibitAddress(label, page)} className="py-1.5 wrap-anywhere">
            {exhibitTitle(label, page)}
            {page ? ` · p. ${page}` : null}
          </li>
        ))}
      </ul>
      <Working>Writing the answer</Working>
    </>
  )
}

/** Said in place of an answer, plainly. */
function Instead({ title, children }: { title: string; children: ReactNode }) {
  return (
    <div className="rounded-2xl border-2 border-dashed border-stack px-4 py-3.5">
      <p className="font-extrabold">{title}</p>
      <p className="text-muted">{children}</p>
    </div>
  )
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
}: AnswerProps) {
  const id = useId()
  const running = state === 'waiting' || state === 'streaming'
  const found = state === 'waiting' ? passagesFound.length : 0
  const askAgain = onRetry && (
    <Button type="button" variant="secondary" onClick={onRetry}>
      Ask again
    </Button>
  )

  return (
    <article aria-labelledby={question ? id : undefined}>
      {question && (
        <h2 className="mb-5.5 flex justify-end">
          <span
            id={id}
            className="max-w-[85%] rounded-2xl rounded-br-sm bg-blue px-4 py-2.5 font-semibold whitespace-pre-wrap text-white wrap-anywhere sm:max-w-[80%]"
          >
            {question}
          </span>
        </h2>
      )}
      {/* Not inside the busy region below, which may hold back what it announces until the
          answer ends. Mounted empty: only changes inside a live region are announced. */}
      <div role="status">
        {found > 0 && (
          <p className="font-bold">
            Found {found} {found === 1 ? 'passage' : 'passages'}
          </p>
        )}
      </div>
      {/* Mounted from the first moment, for the same reason. */}
      <div aria-live="polite" aria-busy={running}>
        {state === 'waiting' && <Found passages={passagesFound} />}
        {/* The server's own sentences for these two are written for developers. */}
        {state === 'refused' ? (
          <Instead title="Not found in your documents">
            None of them contain an answer to this.
          </Instead>
        ) : state === 'no-documents' ? (
          <Instead title="No documents to read yet">Add a source, then ask again.</Instead>
        ) : (
          content && (
            <AnswerText content={content} citations={citations} active={active} onOpen={onOpen} />
          )
        )}
        {state === 'uncited' && (
          <p className="mt-3 flex items-start gap-1.5 text-[0.78rem] text-muted">
            <Info aria-hidden="true" className="mt-0.5 size-3.5 shrink-0" />
            No source cited. Check this before relying on it.
          </p>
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
          <div className="mt-4.5">
            <ExhibitList
              citations={citations}
              passages={passagesFound}
              active={active}
              onOpen={onOpen}
            />
          </div>
        )}
      </div>
      {footer && <div className="mt-4 flex flex-wrap items-center gap-x-4 gap-y-1">{footer}</div>}
    </article>
  )
}
