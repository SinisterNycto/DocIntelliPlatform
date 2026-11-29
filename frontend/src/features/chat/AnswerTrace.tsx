// The trace of one answer in the thread: reads it from the API for TracePanel.
import { ChevronRight, PanelRight } from 'lucide-react'
import { useId, useState } from 'react'
import { ApiError } from '@/api/errors'
import { useTrace } from '@/api/queries'
import { TracePanel } from '@/features/evidence/TracePanel'
import { cn } from '@/ui/cn'
import { LoadFailure } from '@/ui/ListState'
import type { Exchange } from './exchanges'

const running = ({ state }: Exchange) => state === 'waiting' || state === 'streaming'

// A turn written here that reached `done`: the server stored it before saying so.
const done = ({ state }: Exchange) =>
  state === 'grounded' || state === 'refused' || state === 'uncited' || state === 'no-documents'

/** The message to ask a trace for, or null when there is none. */
function traceId(exchange: Exchange): string | null {
  const { message } = exchange
  return (message ? message.has_trace : done(exchange)) ? exchange.messageId : null
}

export function AnswerTrace({ exchange }: { exchange: Exchange }) {
  const id = traceId(exchange)
  const trace = useTrace(id)

  if (running(exchange)) {
    return <p className="text-sm text-muted">The trace appears when the answer is finished.</p>
  }
  if (id === null) return <TracePanel trace={null} status="none" />
  if (trace.data) {
    return <TracePanel trace={trace.data} status="ready" citations={exchange.citations} />
  }
  if (trace.error instanceof ApiError && trace.error.status === 404) {
    return <TracePanel trace={null} status="gone" />
  }
  if (trace.error) {
    return (
      <LoadFailure
        error={trace.error}
        retrying={trace.isFetching}
        onRetry={() => void trace.refetch()}
      />
    )
  }
  return <TracePanel trace={null} status="loading" />
}

const LABEL = 'How this was found'
// A question can be thousands of characters; a name only has to tell answers apart.
const NAMED_CHARS = 120

/** The control's accessible name: which answer it belongs to, when the question is known. */
function nameFor({ question }: Exchange): string {
  if (!question) return LABEL
  const short =
    question.length > NAMED_CHARS ? `${question.slice(0, NAMED_CHARS).trimEnd()}…` : question
  return `${LABEL}: ${short}`
}

// Every finished answer: one that is stored (an expired trace says so), or done here.
const hasControl = (exchange: Exchange) =>
  exchange.state !== 'unanswered' &&
  !running(exchange) &&
  Boolean(exchange.message || traceId(exchange))

const control =
  '-ml-2 inline-flex min-h-8 items-center gap-1 rounded-md px-2 text-sm font-semibold text-blue hover:bg-ink/5 pointer-coarse:min-h-11'

/** For screens with the trace column: points it at this answer. */
export function TraceButton({
  exchange,
  current,
  onPick,
}: {
  exchange: Exchange
  /** The column is showing this answer. */
  current: boolean
  onPick: () => void
}) {
  if (!hasControl(exchange)) return null
  return (
    <div className="mt-1">
      <button
        type="button"
        aria-label={nameFor(exchange)}
        aria-current={current ? 'true' : undefined}
        onClick={onPick}
        className={cn(control, current && 'bg-tint')}
      >
        <PanelRight aria-hidden="true" className="size-4" />
        {LABEL}
      </button>
    </div>
  )
}

/**
 * "How this was found", closed until asked, for screens without room to keep it open.
 * Nothing for a question without an answer, or an answer still being written.
 */
export function TraceDisclosure({
  exchange,
  onToggle,
}: {
  exchange: Exchange
  onToggle: () => void
}) {
  const [open, setOpen] = useState(false)
  const id = useId()
  if (!hasControl(exchange)) return null
  const name = nameFor(exchange)

  return (
    <div className="mt-1">
      <button
        type="button"
        aria-label={name}
        aria-expanded={open}
        aria-controls={open ? id : undefined}
        onClick={() => {
          onToggle()
          setOpen(!open)
        }}
        className={control}
      >
        <ChevronRight
          aria-hidden="true"
          className={cn('size-4 transition-transform duration-150', open && 'rotate-90')}
        />
        {LABEL}
      </button>
      {open && (
        <div id={id} role="region" aria-label={name} className="mt-2">
          <AnswerTrace exchange={exchange} />
        </div>
      )}
    </div>
  )
}
