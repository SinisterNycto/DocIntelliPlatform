// The trace of one answer in the thread: reads it from the API for TracePanel.
import { ChevronRight } from 'lucide-react'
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
  if (trace.data) return <TracePanel trace={trace.data} status="ready" />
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
  if (exchange.state === 'unanswered' || running(exchange)) return null
  if (!exchange.message && !traceId(exchange)) return null

  return (
    <div className="mt-1">
      <button
        type="button"
        aria-expanded={open}
        aria-controls={open ? id : undefined}
        onClick={() => {
          onToggle()
          setOpen(!open)
        }}
        className="-ml-2 inline-flex min-h-8 items-center gap-1 rounded-md px-2 text-sm font-semibold text-blue hover:bg-ink/5 pointer-coarse:min-h-11"
      >
        <ChevronRight
          aria-hidden="true"
          className={cn('size-4 transition-transform duration-150', open && 'rotate-90')}
        />
        How this was found
      </button>
      {open && (
        <div id={id} className="mt-2">
          <AnswerTrace exchange={exchange} />
        </div>
      )}
    </div>
  )
}
