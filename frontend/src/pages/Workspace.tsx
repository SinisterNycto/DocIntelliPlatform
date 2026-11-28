// The chat workspace: rail, the thread's questions and answers, and the exhibit sheet.
import { useEffect, useRef, useState } from 'react'
import { Link, useParams } from 'react-router-dom'
import type { Schema } from '@/api/client'
import { ApiError, describeError } from '@/api/errors'
import { useDocuments, useMessages, useProject, useSources, useThreads } from '@/api/queries'
import { Answer } from '@/features/chat/Answer'
import { Composer } from '@/features/chat/Composer'
import { EvidencePanel } from '@/features/chat/EvidencePanel'
import { buildExchanges, type Exchange } from '@/features/chat/exchanges'
import { Feedback } from '@/features/chat/Feedback'
import { Rail } from '@/features/chat/Rail'
import { useSendMessage } from '@/features/chat/useSendMessage'
import { useStickToBottom } from '@/features/chat/useStickToBottom'
import { Announcement, errorMessage } from '@/ui/Announcement'
import { AppPage } from '@/ui/AppPage'
import { Button } from '@/ui/Button'
import { EmptyState } from '@/ui/EmptyState'
import { LoadFailure, LoadingRows } from '@/ui/ListState'
import { Notice } from '@/ui/Notice'

type Selection = { messageId: string; n: number }

const idOf = (exchange: Exchange) => exchange.messageId ?? 'live'

/** The exhibit on the sheet: the one opened, else the latest answer's first. */
function shownExhibit(exchanges: Exchange[], selected: Selection | null) {
  const chosen =
    selected &&
    exchanges.find(
      (e) => idOf(e) === selected.messageId && e.citations.some((c) => c.n === selected.n),
    )
  if (chosen) return { exchange: chosen, n: selected.n }
  const latest = exchanges.at(-1)
  return latest?.citations.length ? { exchange: latest, n: latest.citations[0].n } : null
}

function noExhibitText(latest: Exchange | undefined): string {
  if (!latest) return 'Ask a question, then open a number to read the passage it came from.'
  if (latest.state === 'waiting' || latest.state === 'streaming') {
    return 'Exhibits appear when the answer is finished.'
  }
  return 'The latest answer has no exhibit.'
}

function EmptySheet({ children }: { children: string }) {
  return (
    <section aria-label="Evidence" className="ml-4 min-h-40 border bg-white px-5 py-5 sm:px-7">
      <h2 className="border-b pb-2.5 font-semibold">Exhibits</h2>
      <p className="mt-4 text-muted">{children}</p>
    </section>
  )
}

// A document being synced again keeps its active version, which still answers.
const answers = (d: Schema['DocumentOut']) =>
  d.status !== 'deleting' && (d.status === 'ready' || (d.chunk_count ?? 0) > 0)

/** What went wrong with a question that was not taken. */
function sendFailure(error: unknown) {
  const message = errorMessage(error)
  if (!(error instanceof ApiError) || error.status !== 401) return message
  return {
    ...message,
    detail: (
      <>
        {message.detail}{' '}
        <Link to="/sign-in" className="text-blue underline">
          Sign in again
        </Link>
      </>
    ),
  }
}

function NothingYet({
  projectId,
  documents,
}: {
  projectId: string
  documents: Schema['DocumentOut'][]
}) {
  if (documents.some(answers)) {
    return (
      <EmptyState title="Ask about these documents">
        Every answer cites the passages it used, or says the documents don't contain it.
      </EmptyState>
    )
  }
  const reading = documents.some((d) => d.status !== 'failed' && d.status !== 'deleting')
  return (
    <EmptyState
      title="No documents ready yet"
      action={
        <Link to={`/app/p/${projectId}/sources`} className="font-semibold text-blue underline">
          Go to sources
        </Link>
      }
    >
      {reading
        ? 'Your documents are still being read. This page updates by itself.'
        : 'Add a web page, a repository or a file, then ask about it.'}
    </EmptyState>
  )
}

function ProjectWorkspace({ projectId }: { projectId: string }) {
  const { threadId = null } = useParams()
  const project = useProject(projectId)
  const threads = useThreads(projectId)
  const messages = useMessages(threadId)
  // Both are read here, so each poll interval sees changes in either list.
  const sources = useSources(projectId)
  const documents = useDocuments(projectId)
  const { send, error, turns, keys, conversation } = useSendMessage(threadId)
  const [selected, setSelected] = useState<Selection | null>(null)
  const scroll = useStickToBottom(threadId)
  const sheet = useRef<HTMLDivElement>(null)
  const questionBox = useRef<HTMLTextAreaElement>(null)

  const exchanges = buildExchanges(messages.data ?? [], turns, keys)
  const latest = exchanges.at(-1)
  const live = turns.at(-1)
  const running = live?.turn.state === 'waiting' || live?.turn.state === 'streaming'
  const shown = shownExhibit(exchanges, selected)
  const shownKey = shown ? `${idOf(shown.exchange)} ${shown.n}` : ''

  // A new exhibit is read from its top.
  useEffect(() => {
    if (sheet.current) sheet.current.scrollTop = 0
  }, [shownKey])

  const missing = (query: { error: unknown }) =>
    query.error instanceof ApiError && query.error.status === 404

  if (missing(project)) {
    const { title, detail } = describeError(project.error)
    return (
      <AppPage aside={false}>
        <h1 className="mb-4 text-xl font-semibold">Chat</h1>
        <Notice
          tone="error"
          title={title}
          action={
            <Link to="/app" className="text-blue underline">
              Back to projects
            </Link>
          }
        >
          {detail}
        </Notice>
      </AppPage>
    )
  }

  const submit = async (content: string) => {
    scroll.pin(true)
    const taken = await send(content)
    // The sheet follows the new answer; a refused question leaves what was open.
    if (taken) setSelected(null)
    return taken
  }

  const open = (exchange: Exchange, n: number) => {
    setSelected({ messageId: idOf(exchange), n })
    // Where the sheet is below the answer, bring it into view.
    sheet.current?.scrollIntoView?.({ block: 'nearest' })
  }

  const title =
    threadId === null
      ? 'New thread'
      : (threads.data?.find((t) => t.id === threadId)?.title ?? 'Thread')
  const noThread = threadId !== null && missing(messages) && !live
  const loading = threadId !== null && messages.isPending && !live
  const unread = threadId !== null && !loading && !messages.data && !live
  const noneReady = documents.data && !documents.data.some(answers)

  const answer = (exchange: Exchange) => {
    if (exchange.state === 'unanswered') {
      return (
        <article>
          <h2 className="mb-3 text-xl leading-snug font-semibold whitespace-pre-wrap wrap-anywhere">
            {exchange.question}
          </h2>
          <p className="text-muted">No answer was stored for this question.</p>
        </article>
      )
    }
    const { message, question, state } = exchange
    const retry =
      exchange === latest && !running && question
        ? () => {
            // The button goes away with the new turn.
            questionBox.current?.focus()
            void submit(question)
          }
        : undefined
    return (
      <Answer
        question={question}
        state={state}
        content={exchange.content}
        citations={exchange.citations}
        passagesFound={exchange.passages}
        error={exchange.error}
        active={shown?.exchange === exchange ? shown.n : null}
        onOpen={(n) => open(exchange, n)}
        onRetry={retry}
        footer={
          // Only a stored, finished answer can be rated.
          message?.status === 'complete' && state !== 'no-documents' && threadId ? (
            <Feedback
              threadId={threadId}
              messageId={message.id}
              feedback={message.feedback ?? null}
            />
          ) : undefined
        }
      />
    )
  }

  return (
    <div className="min-h-dvh lg:grid lg:grid-cols-[16.75rem_minmax(0,1fr)] xl:h-dvh xl:grid-cols-[16.75rem_minmax(0,1fr)_clamp(26rem,39vw,35rem)] xl:grid-rows-[minmax(0,1fr)]">
      <Rail
        projectId={projectId}
        projectName={project.data?.name}
        threadId={threadId}
        sources={sources}
        documents={documents}
        className="max-h-[45dvh] border-b lg:sticky lg:top-0 lg:row-span-2 lg:h-dvh lg:max-h-none lg:border-r lg:border-b-0 xl:row-span-1 xl:h-auto"
      />

      <main className="flex h-dvh min-h-0 min-w-0 flex-col xl:h-auto">
        <header className="border-b px-4 py-3 sm:px-10">
          <h1 className="truncate text-sm font-semibold">{title}</h1>
        </header>

        <div
          ref={scroll.ref}
          onScroll={scroll.onScroll}
          data-testid="thread-scroll"
          className="min-h-0 flex-1 overflow-y-auto px-4 py-6 sm:px-10"
        >
          {noThread ? (
            <Notice
              tone="error"
              title={describeError(messages.error).title}
              action={
                <Link to={`/app/p/${projectId}`} className="text-blue underline">
                  Start a new thread
                </Link>
              }
            >
              {describeError(messages.error).detail}
            </Notice>
          ) : loading ? (
            <LoadingRows label="Loading the thread" />
          ) : unread ? (
            <LoadFailure
              error={messages.error}
              retrying={messages.isFetching}
              onRetry={() => void messages.refetch()}
            />
          ) : exchanges.length === 0 ? (
            documents.data && <NothingYet projectId={projectId} documents={documents.data} />
          ) : (
            <>
              {messages.hasNextPage && (
                <div className="mb-8">
                  <Button
                    type="button"
                    variant="secondary"
                    busy={messages.isFetchingNextPage}
                    onClick={() => {
                      scroll.pin(false)
                      void messages.fetchNextPage()
                    }}
                  >
                    Load earlier
                  </Button>
                  <div role="alert">
                    {messages.isFetchNextPageError && (
                      <p className="mt-2 text-sm text-danger">
                        {describeError(messages.error).title}
                      </p>
                    )}
                  </div>
                </div>
              )}
              <div className="space-y-12">
                {exchanges.map((exchange) => (
                  <div key={exchange.key}>{answer(exchange)}</div>
                ))}
              </div>
            </>
          )}
        </div>

        {!noThread && (
          <div className="px-4 pb-4 sm:px-10 sm:pb-6">
            <Announcement message={error ? sendFailure(error) : null} />
            {noneReady && exchanges.length > 0 && (
              <p className="mb-2 text-sm text-warn">
                No documents are ready yet.{' '}
                <Link to={`/app/p/${projectId}/sources`} className="text-blue underline">
                  Go to sources
                </Link>
              </p>
            )}
            <div className="mt-2">
              <Composer
                // A draft belongs to the thread it was typed in.
                key={conversation}
                onSend={submit}
                running={running}
                inputRef={questionBox}
              />
            </div>
          </div>
        )}
      </main>

      <div
        ref={sheet}
        className="min-w-0 border-t bg-tint py-5 pr-4 lg:col-start-2 xl:col-start-auto xl:min-h-0 xl:overflow-y-auto xl:border-t-0 xl:pr-6 xl:[&_[role=tabpanel]]:min-h-[32rem]"
      >
        {shown ? (
          <EvidencePanel
            // A fresh sheet per answer: nothing of another answer's passage carries over.
            key={shown.exchange.key}
            content={shown.exchange.content}
            citations={shown.exchange.citations}
            passages={shown.exchange.passages}
            selected={shown.n}
            onSelect={(n) => setSelected({ messageId: idOf(shown.exchange), n })}
          />
        ) : (
          <EmptySheet>{noExhibitText(latest)}</EmptySheet>
        )}
        {/* Task 9: "How this was found" goes here, under the sheet. */}
      </div>
    </div>
  )
}

export default function Workspace() {
  const { projectId = '' } = useParams()
  // Keyed, so a switch of project drops the stream, the selection and the typed text.
  return <ProjectWorkspace key={projectId} projectId={projectId} />
}
