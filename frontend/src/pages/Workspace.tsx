// The chat workspace: rail, the thread's questions and answers, and the exhibit sheet.
// From 1280 px three columns with the trace under the sheet; below, the trace is behind
// "How this was found"; below 768 px one column, the rail in a drawer and the sheet at the
// bottom.
import { Menu } from 'lucide-react'
import { useEffect, useRef, useState } from 'react'
import { Link, useParams } from 'react-router-dom'
import type { Schema } from '@/api/client'
import { ApiError, describeError } from '@/api/errors'
import { useDocuments, useMessages, useProject, useSources, useThreads } from '@/api/queries'
import { AccountButton } from '@/auth/provider'
import { Answer } from '@/features/chat/Answer'
import { AnswerTrace, TraceButton, TraceDisclosure } from '@/features/chat/AnswerTrace'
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
import { cn } from '@/ui/cn'
import { Drawer } from '@/ui/Drawer'
import { EmptyState } from '@/ui/EmptyState'
import { LoadFailure, LoadingRows } from '@/ui/ListState'
import { Notice } from '@/ui/Notice'
import { useLayout } from '@/ui/useLayout'
import { useTitle } from '@/ui/useTitle'

type Selection = { messageId: string; n: number }

const idOf = (exchange: Exchange) => exchange.messageId ?? 'live'

/** The exhibit on the sheet: the one opened, else the latest answer's first. */
function shownExhibit(exchanges: Exchange[], selected: Selection | null) {
  const chosen =
    selected &&
    exchanges.find(
      (e) => idOf(e) === selected.messageId && e.citations.some((c) => c.n === selected.n),
    )
  if (chosen) return { exchange: chosen, n: selected.n, opened: true }
  const latest = exchanges.at(-1)
  return latest?.citations.length
    ? { exchange: latest, n: latest.citations[0].n, opened: false }
    : null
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
        <Link
          to={`/app/p/${projectId}/sources`}
          className="font-semibold text-blue underline pointer-coarse:inline-flex pointer-coarse:min-h-11 pointer-coarse:items-center"
        >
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
  const layout = useLayout()
  const phone = layout === 'phone'
  // The phone's two overlays. The bottom sheet opens only for a number that was chosen.
  const [menuOpen, setMenuOpen] = useState(false)
  const [sheetOpen, setSheetOpen] = useState(false)
  // What was pressed to open the sheet, and the drawer's button: focus goes back there.
  const opener = useRef<HTMLElement | null>(null)
  const menuButton = useRef<HTMLButtonElement>(null)
  // The answer whose "How this was found" was pressed on a wide screen. A new object per
  // press, so that pressing again goes to the trace again.
  const [traceOf, setTraceOf] = useState<{ key: string } | null>(null)
  const traceHeading = useRef<HTMLHeadingElement>(null)
  const scroll = useStickToBottom(threadId)
  const sheet = useRef<HTMLDivElement>(null)
  const questionBox = useRef<HTMLTextAreaElement>(null)

  const exchanges = buildExchanges(messages.data ?? [], turns, keys)
  const latest = exchanges.at(-1)
  const live = turns.at(-1)
  const running = live?.turn.state === 'waiting' || live?.turn.state === 'streaming'
  const shown = shownExhibit(exchanges, selected)
  const shownKey = shown ? `${idOf(shown.exchange)} ${shown.n}` : ''
  const inSheet = phone && sheetOpen && shown?.opened ? shown : null
  // Marked in the answer: on a phone, only while its sheet is open.
  const pressed = phone ? inSheet : shown
  // The wide screen's trace is of the answer asked about, else of the one on the sheet,
  // else of the latest one.
  const traced = exchanges.find((e) => e.key === traceOf?.key) ?? shown?.exchange ?? latest

  // The trace is in another column, often below the sheet: go there.
  useEffect(() => {
    if (!traceOf) return
    traceHeading.current?.scrollIntoView?.({ block: 'start' })
    traceHeading.current?.focus({ preventScroll: true })
  }, [traceOf])

  // An overlay does not come back by itself when the screen is narrow again.
  useEffect(() => {
    if (!phone) {
      setMenuOpen(false)
      setSheetOpen(false)
    }
  }, [phone])
  // Nor on returning to a thread (the browser's back button leaves an open sheet).
  useEffect(() => setSheetOpen(false), [threadId])

  // A new exhibit is read from its top.
  useEffect(() => {
    if (sheet.current) sheet.current.scrollTop = 0
  }, [shownKey])

  const missing = (query: { error: unknown }) =>
    query.error instanceof ApiError && query.error.status === 404
  const title =
    threadId === null
      ? 'New thread'
      : (threads.data?.find((t) => t.id === threadId)?.title ?? 'Thread')
  useTitle(title)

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
    if (taken) {
      setSelected(null)
      setSheetOpen(false)
      setTraceOf(null)
    }
    return taken
  }

  // Opening an exhibit also points the trace back at its answer.
  const select = (exchange: Exchange, n: number) => {
    setSelected({ messageId: idOf(exchange), n })
    setTraceOf(null)
  }

  const open = (exchange: Exchange, n: number) => {
    select(exchange, n)
    if (phone) setSheetOpen(true)
  }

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
        active={pressed?.exchange === exchange ? pressed.n : null}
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

  const rail = (className: string, onClose?: () => void) => (
    <Rail
      projectId={projectId}
      projectName={project.data?.name}
      threadId={threadId}
      sources={sources}
      documents={documents}
      className={className}
      onClose={onClose}
    />
  )

  const sheetPanel = (of: NonNullable<typeof shown>, inDrawer = false) => (
    <EvidencePanel
      // A fresh sheet per answer: nothing of another answer's passage carries over.
      key={of.exchange.key}
      content={of.exchange.content}
      citations={of.exchange.citations}
      passages={of.exchange.passages}
      selected={of.n}
      onSelect={(n) => select(of.exchange, n)}
      tabs={inDrawer ? 'top' : 'side'}
      // The passage scrolls in its own box, so it can open at the mark. In a drawer the
      // sheet does that by itself.
      bounded={!inDrawer}
      onClose={inDrawer ? () => setSheetOpen(false) : undefined}
    />
  )

  // Between 768 and 1280 px: three columns, or on an upright screen the sheet under the chat.
  const columns = {
    phone: 'flex flex-col',
    medium:
      'grid grid-cols-[15rem_minmax(0,1fr)] grid-rows-[minmax(0,3fr)_minmax(0,2fr)] max-lg:landscape:grid-cols-[12rem_minmax(0,1fr)_19rem] max-lg:landscape:grid-rows-[minmax(0,1fr)] lg:grid-cols-[15rem_minmax(0,1fr)_clamp(22rem,36vw,28rem)] lg:grid-rows-[minmax(0,1fr)]',
    wide: 'grid grid-cols-[16.75rem_minmax(0,1fr)_clamp(26rem,39vw,35rem)] grid-rows-[minmax(0,1fr)]',
  }[layout]

  return (
    <div className={cn('h-dvh', columns)}>
      {!phone &&
        rail(
          cn(
            'border-r',
            layout === 'medium' && 'row-span-2 max-lg:landscape:row-span-1 lg:row-span-1',
          ),
        )}

      <main className="flex min-h-0 min-w-0 flex-1 flex-col">
        <header
          className={cn(
            'flex items-center gap-2 border-b',
            phone ? 'px-3 py-1.5' : 'px-4 py-3 sm:px-8',
          )}
        >
          {phone && (
            <button
              ref={menuButton}
              type="button"
              aria-label="Threads and sources"
              aria-haspopup="dialog"
              onClick={() => setMenuOpen(true)}
              className="-ml-1.5 grid size-11 shrink-0 place-items-center rounded-md hover:bg-tint"
            >
              <Menu aria-hidden="true" className="size-5" />
            </button>
          )}
          <h1 className="min-w-0 flex-1 truncate text-sm font-semibold">{title}</h1>
          {phone && <AccountButton />}
        </header>

        <div
          ref={scroll.ref}
          onScroll={scroll.onScroll}
          // Noted before the click is handled: it may open the sheet.
          onClickCapture={(event) => {
            const button = (event.target as Element).closest('button')
            if (button) opener.current = button
          }}
          data-testid="thread-scroll"
          className={cn('min-h-0 flex-1 overflow-y-auto px-4 py-6', !phone && 'sm:px-8 xl:px-10')}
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
                  <div key={exchange.key}>
                    {answer(exchange)}
                    {layout === 'wide' ? (
                      <TraceButton
                        exchange={exchange}
                        current={traced === exchange}
                        onPick={() => setTraceOf({ key: exchange.key })}
                      />
                    ) : (
                      // Opening it must not be taken for new text to scroll down to.
                      <TraceDisclosure exchange={exchange} onToggle={() => scroll.pin(false)} />
                    )}
                  </div>
                ))}
              </div>
            </>
          )}
        </div>

        {!noThread && (
          <div className={cn('px-4 pb-4', !phone && 'sm:px-8 sm:pb-6 xl:px-10')}>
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

      {!phone && (
        <div
          ref={sheet}
          className={cn(
            'min-h-0 min-w-0 overflow-y-auto bg-tint py-5 pr-4',
            layout === 'wide'
              ? 'pr-6 [&_[role=tabpanel]]:min-h-[min(32rem,55dvh)]'
              : // The sheet fills this column and no more: `cqh` is its height.
                'col-start-2 border-t [--sheet-max:max(16rem,100cqh)] [container-type:size] max-lg:landscape:col-start-3 max-lg:landscape:border-t-0 lg:col-start-3 lg:border-t-0',
          )}
        >
          {shown ? sheetPanel(shown) : <EmptySheet>{noExhibitText(latest)}</EmptySheet>}
          {layout === 'wide' && traced && traced.state !== 'unanswered' && (
            <section
              aria-labelledby="trace-heading trace-question"
              // In line with the sheet's left edge.
              className={cn('mt-6', shown ? 'ml-[3.25rem]' : 'ml-4')}
            >
              <div className="mb-3">
                <h2
                  id="trace-heading"
                  ref={traceHeading}
                  tabIndex={-1}
                  className="scroll-mt-4 font-semibold"
                >
                  How this answer was found
                </h2>
                {traced.question && (
                  <p id="trace-question" className="line-clamp-2 text-sm text-muted wrap-anywhere">
                    {traced.question}
                  </p>
                )}
              </div>
              <AnswerTrace key={traced.key} exchange={traced} />
            </section>
          )}
        </div>
      )}

      {phone && (
        <>
          <Drawer
            side="left"
            label="Threads and sources"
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
              {rail('flex-1', () => setMenuOpen(false))}
            </div>
          </Drawer>
          <Drawer
            side="bottom"
            label="Exhibit"
            open={inSheet !== null}
            onClose={() => setSheetOpen(false)}
            initialFocus='[role="tab"][aria-selected="true"]'
            returnFocus={() => (opener.current?.isConnected ? opener.current : questionBox.current)}
          >
            {inSheet && (
              <div className="flex min-h-0 flex-col pt-2">{sheetPanel(inSheet, true)}</div>
            )}
          </Drawer>
        </>
      )}
    </div>
  )
}

export default function Workspace() {
  const { projectId = '' } = useParams()
  // Keyed, so a switch of project drops the stream, the selection and the typed text.
  return <ProjectWorkspace key={projectId} projectId={projectId} />
}
