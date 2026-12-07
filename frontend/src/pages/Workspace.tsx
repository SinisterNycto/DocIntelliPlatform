// The chat screen: the conversation's questions and answers, and beside them the passage page.
// From 768 px the rail is beside them (AppShell); below it, the rail is a drawer and the passage
// a bottom sheet.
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
import { ThreadList } from '@/features/chat/ThreadList'
import { useSendMessage } from '@/features/chat/useSendMessage'
import { useStickToBottom } from '@/features/chat/useStickToBottom'
import { isSampleSource, SAMPLE_QUESTIONS } from '@/features/sample/sample'
import { SuggestedQuestions } from '@/features/sample/SuggestedQuestions'
import { Announcement, errorMessage } from '@/ui/Announcement'
import { AppShell } from '@/ui/AppShell'
import { MissingProject } from '@/ui/MissingProject'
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

/** The source on the passage page: the one opened, else the latest answer's first. */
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
    return 'Sources appear when the answer is finished.'
  }
  return 'The latest answer has no source.'
}

function EmptySheet({ children }: { children: string }) {
  return (
    <section aria-label="Evidence" className="card shrink-0 p-5">
      <h2 className="border-b border-faint pb-3 text-[0.9375rem] font-extrabold">Sources</h2>
      <p className="mt-3.5 text-muted">{children}</p>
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
  canManage,
  isMember,
  onAsk,
}: {
  projectId: string
  documents: Schema['DocumentOut'][]
  canManage: boolean
  /** Known not to be allowed (the project has answered), as opposed to not known yet. */
  isMember: boolean
  /** Given for the sample docs: their first questions are offered. */
  onAsk?: (question: string) => void
}) {
  if (documents.some(answers)) {
    return (
      <EmptyState
        title="Ask about these documents"
        action={onAsk && <SuggestedQuestions questions={SAMPLE_QUESTIONS} onAsk={onAsk} />}
      >
        Every answer cites the passages it used, or says the documents don't contain it.
      </EmptyState>
    )
  }
  const reading = documents.some((d) => d.status !== 'failed' && d.status !== 'deleting')
  return (
    <EmptyState
      title="No documents ready yet"
      action={
        canManage && (
          <Link
            to={`/app/p/${projectId}/sources`}
            className="font-bold text-blue underline pointer-coarse:inline-flex pointer-coarse:min-h-11 pointer-coarse:items-center"
          >
            Go to sources
          </Link>
        )
      }
    >
      {reading
        ? 'Your documents are still being read. This page updates by itself.'
        : canManage
          ? 'Add a web page, a repository or a file, then ask about it.'
          : isMember
            ? 'An admin has to add documents before you can ask about them.'
            : 'Documents appear here once they are added and read.'}
    </EmptyState>
  )
}

function ProjectWorkspace({ projectId }: { projectId: string }) {
  const { threadId = null } = useParams()
  const project = useProject(projectId)
  const threads = useThreads(projectId)
  const messages = useMessages(threadId)
  // Both are read here, so each poll interval sees changes in either list. A running sync is
  // what keeps the documents being read again; the sources also say if this is the sample.
  const sources = useSources(projectId)
  const documents = useDocuments(projectId)
  const { send, error, turns, keys, conversation } = useSendMessage(threadId)
  const [selected, setSelected] = useState<Selection | null>(null)
  const layout = useLayout()
  const phone = layout === 'phone'
  // The phone's bottom sheet. It opens only for a number that was chosen.
  const [sheetOpen, setSheetOpen] = useState(false)
  // What was pressed to open it: focus goes back there.
  const opener = useRef<HTMLElement | null>(null)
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
  // An overlay does not come back by itself when the screen is narrow again.
  useEffect(() => {
    if (!phone) setSheetOpen(false)
  }, [phone])
  // Nor on returning to a thread (the browser's back button leaves an open sheet).
  useEffect(() => setSheetOpen(false), [threadId])

  // A new source is read from its top.
  useEffect(() => {
    if (sheet.current) sheet.current.scrollTop = 0
  }, [shownKey])

  const missing = (query: { error: unknown }) =>
    query.error instanceof ApiError && query.error.status === 404
  const title =
    threadId === null
      ? 'New chat'
      : (threads.data?.find((t) => t.id === threadId)?.title ?? 'Conversation')
  useTitle(title)

  if (missing(project)) {
    return (
      <AppShell current="chat">
        <main className="px-4 py-5 sm:px-9 sm:py-6">
          <h1 className="mb-6 text-[1.625rem] leading-[1.15] font-extrabold tracking-[-0.025em]">
            Chat
          </h1>
          <div className="max-w-2xl">
            <MissingProject error={project.error} />
          </div>
        </main>
      </AppShell>
    )
  }

  const submit = async (content: string) => {
    scroll.pin(true)
    const taken = await send(content)
    // The sheet follows the new answer; a refused question leaves what was open.
    if (taken) {
      setSelected(null)
      setSheetOpen(false)
    }
    return taken
  }

  const select = (exchange: Exchange, n: number) => setSelected({ messageId: idOf(exchange), n })

  const open = (exchange: Exchange, n: number) => {
    select(exchange, n)
    if (phone) setSheetOpen(true)
  }

  const noThread = threadId !== null && missing(messages) && !live
  const loading = threadId !== null && messages.isPending && !live
  const unread = threadId !== null && !loading && !messages.data && !live
  // Only what the API says: nothing is offered before it is known.
  const canManage = project.data?.can_manage === true
  // A member only once the project has answered: the copy for one must not flash for an admin.
  const isMember = project.data !== undefined && !project.data.can_manage
  const noneReady = documents.data && !documents.data.some(answers)
  // The sample's first questions, until its first conversation.
  const suggest = sources.data?.some(isSampleSource) === true && threads.data?.length === 0
  const ask = (question: string) => {
    // The suggestion goes away with the new turn.
    questionBox.current?.focus()
    void submit(question)
  }

  const answer = (exchange: Exchange) => {
    if (exchange.state === 'unanswered') {
      return (
        <article>
          <h2 className="mb-5.5 flex justify-end">
            <span className="max-w-[85%] rounded-2xl rounded-br-sm bg-blue px-4 py-2.5 font-semibold whitespace-pre-wrap text-white wrap-anywhere sm:max-w-[80%]">
              {exchange.question}
            </span>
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

  const sheetPanel = (of: NonNullable<typeof shown>, inDrawer = false) => (
    <EvidencePanel
      // A fresh page per answer: nothing of another answer's passage carries over.
      key={of.exchange.key}
      content={of.exchange.content}
      citations={of.exchange.citations}
      passages={of.exchange.passages}
      selected={of.n}
      onSelect={(n) => select(of.exchange, n)}
      onClose={inDrawer ? () => setSheetOpen(false) : undefined}
    />
  )

  // Between 768 and 1280 px: two columns, or on an upright screen the passage under the chat.
  const columns = {
    phone: 'flex flex-col',
    medium:
      'grid grid-cols-[minmax(0,1fr)] grid-rows-[minmax(0,3fr)_minmax(0,2fr)] max-lg:landscape:grid-cols-[minmax(0,1fr)_19rem] max-lg:landscape:grid-rows-[minmax(0,1fr)] lg:grid-cols-[minmax(0,1fr)_clamp(20rem,32vw,26rem)] lg:grid-rows-[minmax(0,1fr)]',
    wide: 'grid grid-cols-[minmax(0,1fr)_clamp(24rem,31vw,27.5rem)] grid-rows-[minmax(0,1fr)]',
  }[layout]
  // The conversation's column, centred once there is more room than it reads well in.
  const lane = 'mx-auto w-full max-w-[52rem]'
  const gutter = phone ? 'px-4' : 'px-6 xl:px-9'
  const heading = <h1 className={cn('min-w-0 truncate font-extrabold', !phone && lane)}>{title}</h1>

  return (
    <AppShell
      fill
      current="chat"
      project={{ id: projectId, name: project.data?.name }}
      threadId={threadId}
      rail={<ThreadList projectId={projectId} activeId={threadId} />}
      barTitle={heading}
    >
      <div className={cn('min-h-0 flex-1', columns)}>
        <main className="flex min-h-0 min-w-0 flex-1 flex-col bg-white">
          {!phone && (
            <header className={cn('shrink-0', gutter)}>
              <div className="border-b border-faint py-4.5 [@media(max-height:30rem)]:py-2">
                {heading}
              </div>
            </header>
          )}

          <div
            ref={scroll.ref}
            onScroll={scroll.onScroll}
            // Noted before the click is handled: it may open the sheet.
            onClickCapture={(event) => {
              const button = (event.target as Element).closest('button')
              if (button) opener.current = button
            }}
            data-testid="thread-scroll"
            // Relative: the hidden labels in an answer are absolutely placed, and without
            // this they escape the scroll area and stretch the whole page.
            className={cn(
              'relative min-h-0 flex-1 overflow-y-auto py-6 [@media(max-height:30rem)]:py-3',
              gutter,
            )}
          >
            <div className={lane}>
              {noThread ? (
                <Notice
                  tone="error"
                  title={describeError(messages.error).title}
                  action={
                    <Link to={`/app/p/${projectId}`} className="font-bold text-blue underline">
                      Start a new chat
                    </Link>
                  }
                >
                  {describeError(messages.error).detail}
                </Notice>
              ) : loading ? (
                <LoadingRows label="Loading the conversation" />
              ) : unread ? (
                <LoadFailure
                  error={messages.error}
                  retrying={messages.isFetching}
                  onRetry={() => void messages.refetch()}
                />
              ) : exchanges.length === 0 ? (
                documents.data && (
                  <NothingYet
                    projectId={projectId}
                    documents={documents.data}
                    canManage={canManage}
                    isMember={isMember}
                    onAsk={suggest ? ask : undefined}
                  />
                )
              ) : (
                <>
                  {messages.hasNextPage && (
                    <div className="mb-8 text-center">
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
                          <p className="mt-2 text-danger">{describeError(messages.error).title}</p>
                        )}
                      </div>
                    </div>
                  )}
                  <div className="space-y-10">
                    {exchanges.map((exchange) => (
                      <div key={exchange.key}>{answer(exchange)}</div>
                    ))}
                  </div>
                </>
              )}
            </div>
          </div>

          {!noThread && (
            <div className={cn('shrink-0 pb-4', gutter, !phone && 'xl:pb-6')}>
              <div className={lane}>
                <Announcement message={error ? sendFailure(error) : null} />
                {noneReady && exchanges.length > 0 && (
                  <p className="mb-2 text-warn">
                    No documents are ready yet.{' '}
                    <Link
                      to={`/app/p/${projectId}/sources`}
                      className="font-bold text-blue underline"
                    >
                      Go to sources
                    </Link>
                  </p>
                )}
                <div className="mt-2">
                  <Composer
                    // A draft belongs to the conversation it was typed in.
                    key={conversation}
                    onSend={submit}
                    running={running}
                    inputRef={questionBox}
                  />
                </div>
              </div>
            </div>
          )}
        </main>

        {!phone && (
          <div
            ref={sheet}
            className={cn(
              'flex min-h-0 min-w-0 flex-col overflow-y-auto bg-page',
              layout === 'wide'
                ? 'p-6'
                : 'border-t border-line p-4 max-lg:landscape:border-t-0 max-lg:landscape:p-3 lg:border-t-0',
            )}
          >
            {shown ? sheetPanel(shown) : <EmptySheet>{noExhibitText(latest)}</EmptySheet>}
          </div>
        )}
      </div>

      {phone && (
        <Drawer
          side="bottom"
          label="Source"
          open={inSheet !== null}
          onClose={() => setSheetOpen(false)}
          initialFocus='[role="tab"][aria-selected="true"]'
          returnFocus={() => (opener.current?.isConnected ? opener.current : questionBox.current)}
        >
          {inSheet && <div className="flex min-h-0 flex-col">{sheetPanel(inSheet, true)}</div>}
        </Drawer>
      )}
    </AppShell>
  )
}

export default function Workspace() {
  const { projectId = '' } = useParams()
  // Keyed, so a switch of project drops the stream, the selection and the typed text.
  return <ProjectWorkspace key={projectId} projectId={projectId} />
}
