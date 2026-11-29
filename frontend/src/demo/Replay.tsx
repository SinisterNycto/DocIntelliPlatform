// The landing page's replay of two recorded answers, in the app's own components.
// Public: no API client, queries or Clerk, and it makes no request.
import { useEffect, useMemo, useRef, useState } from 'react'
import { Answer } from '@/features/chat/Answer'
import { applyEvent, startTurn, type Turn } from '@/features/chat/turn'
import { ExhibitSheet } from '@/features/evidence/ExhibitSheet'
import { claimBefore } from '@/features/evidence/markers'
import { TracePanel } from '@/features/evidence/TracePanel'
import { Button } from '@/ui/Button'
import { cn } from '@/ui/cn'
import { Drawer } from '@/ui/Drawer'
import { useLayout } from '@/ui/useLayout'
import { firstTokenMs, playback, recordedRuns, type Run } from './playback'

const MAX_GAP_MS = 600
const NAMES: Record<Run['id'], string> = { cited: 'A cited answer', refused: 'A refusal' }

const reducedMotion = () => window.matchMedia?.('(prefers-reduced-motion: reduce)').matches ?? false

const running = (turn: Turn) => turn.state === 'waiting' || turn.state === 'streaming'

/** One run's events applied as their time comes; all at once when motion is reduced. */
function usePlayback() {
  const [index, setIndex] = useState(0)
  const run = recordedRuns[index]
  const steps = useMemo(() => playback(run, { maxGapMs: MAX_GAP_MS }), [run])
  const [still] = useState(reducedMotion)
  const [shown, setShown] = useState(() => (still ? steps.length : 0))
  const [playing, setPlaying] = useState(!still)

  useEffect(() => {
    if (!playing) return
    const timers = steps.map((step, i) =>
      setTimeout(() => {
        setShown(i + 1)
        if (i === steps.length - 1) setPlaying(false)
      }, step.at),
    )
    return () => timers.forEach(clearTimeout)
  }, [playing, steps])

  const turn = useMemo(
    () =>
      steps
        .slice(0, shown)
        .reduce((soFar, step) => applyEvent(soFar, step.event), startTurn(run.question)),
    [run, steps, shown],
  )

  return {
    run,
    turn,
    index,
    playing,
    /** Whether anything moves, and so can be skipped or played again. */
    still,
    choose(next: number) {
      setIndex(next)
      setShown(still ? recordedRuns[next].events.length : 0)
      setPlaying(!still)
    },
    skip() {
      setShown(steps.length)
      setPlaying(false)
    },
    again() {
      setShown(0)
      setPlaying(true)
    },
  }
}

function Sheet({
  turn,
  selected,
  onSelect,
  onClose,
  inDrawer = false,
}: {
  turn: Turn
  selected: number
  onSelect: (n: number) => void
  onClose?: () => void
  inDrawer?: boolean
}) {
  const citation = turn.citations.find((c) => c.n === selected) ?? turn.citations[0]
  const { n, chunk_id, label, url, page } = citation
  const passage = turn.passages.find((p) => p.chunk_id === chunk_id)
  return (
    <ExhibitSheet
      numbers={turn.citations.map((c) => c.n)}
      selected={n}
      claim={claimBefore(turn.content, n)}
      status={passage ? 'ready' : 'gone'}
      exhibit={
        passage
          ? {
              n,
              label,
              url: url ?? null,
              page: page ?? null,
              headingPath: passage.heading_path,
              text: passage.text,
              active: true,
            }
          : null
      }
      onSelect={onSelect}
      onClose={onClose}
      tabs={inDrawer ? 'top' : 'side'}
      bounded={!inDrawer}
    />
  )
}

function Trace({ run, turn }: { run: Run; turn: Turn }) {
  return running(turn) ? (
    <p className="text-sm text-muted">The trace appears when the answer is finished.</p>
  ) : (
    // Keyed, so each run starts with its used rows.
    <TracePanel key={run.id} trace={run.trace} status="ready" citations={turn.citations} />
  )
}

export function Replay() {
  const { run, turn, index, playing, still, choose, skip, again } = usePlayback()
  const layout = useLayout()
  const phone = layout === 'phone'
  const wide = layout === 'wide'
  // The exhibit the reader opened; else the first one, as in the app.
  const [selected, setSelected] = useState<number | null>(null)
  const [sheetOpen, setSheetOpen] = useState(false)
  const [traceOpen, setTraceOpen] = useState(false)
  const opener = useRef<HTMLElement | null>(null)
  const evidence = useRef<HTMLDivElement>(null)
  const exhibit = turn.citations.length ? (selected ?? turn.citations[0].n) : null
  const inSheet = phone && sheetOpen && exhibit !== null

  // Another exhibit is read from its top.
  useEffect(() => {
    if (evidence.current) evidence.current.scrollTop = 0
  }, [exhibit, index])

  const pick = (next: number) => {
    setSelected(null)
    setSheetOpen(false)
    setTraceOpen(false)
    choose(next)
  }

  const open = (n: number) => {
    setSelected(n)
    if (phone) setSheetOpen(true)
    // Below the answer, or past the bottom of the screen, the sheet would change unseen.
    else evidence.current?.scrollIntoView?.({ block: 'nearest' })
  }

  const seconds = (firstTokenMs(run) / 1000).toFixed(1)

  return (
    <section aria-label="Recorded answers">
      <div className="flex flex-wrap items-center gap-x-6 gap-y-2">
        <div role="group" aria-label="Which run" className="flex gap-2">
          {recordedRuns.map(({ id }, i) => (
            <Button
              key={id}
              type="button"
              variant="secondary"
              aria-pressed={i === index}
              onClick={() => pick(i)}
              className="px-3 aria-pressed:border-ink aria-pressed:bg-ink aria-pressed:text-white aria-pressed:hover:bg-ink"
            >
              {NAMES[id]}
            </Button>
          ))}
        </div>
        <div className="order-last basis-full text-sm lg:order-none lg:basis-auto">
          <p>
            Recorded answer · {run.model} · {run.recorded_at.slice(0, 10)} · first token after{' '}
            {`${seconds}\u00a0s`}
          </p>
          <p className="text-muted">
            A real run, picked as an example. Pauses are cut to {`${MAX_GAP_MS / 1000}\u00a0s`}; the
            times shown are the recorded ones.
          </p>
        </div>
        {!still && (
          <Button
            type="button"
            variant="quiet"
            onClick={playing ? skip : again}
            className="ml-auto px-3"
          >
            {playing ? 'Skip' : 'Play again'}
          </Button>
        )}
      </div>

      {/* The app's two halves. From 1024 px they keep one height, so nothing below jumps. */}
      <div
        className={cn(
          'mt-3 grid grid-cols-[minmax(0,1fr)] overflow-hidden rounded-lg border',
          !phone &&
            'lg:h-[44rem] lg:max-h-[max(30rem,calc(100dvh-3rem))] lg:grid-cols-[minmax(0,1fr)_minmax(22rem,28rem)] lg:grid-rows-[minmax(0,1fr)] xl:grid-cols-[minmax(0,1fr)_35rem]',
        )}
      >
        <div
          role="region"
          aria-label="Question and answer"
          tabIndex={0}
          // Noted before the click is handled: it may open the sheet.
          onClickCapture={(event) => {
            const button = (event.target as Element).closest('button')
            if (button) opener.current = button
          }}
          className="min-w-0 overflow-y-auto px-4 py-5 focus-visible:-outline-offset-2 sm:px-8 sm:py-6"
        >
          <Answer
            key={run.id}
            // It plays by itself, and would otherwise be read out over the page.
            announce={false}
            question={turn.question}
            state={turn.state}
            content={turn.content}
            citations={turn.citations}
            passagesFound={turn.passages}
            error={turn.error}
            active={phone && !inSheet ? null : exhibit}
            onOpen={open}
          />
          {!wide && (
            <div className="mt-5">
              <Button
                type="button"
                variant="quiet"
                aria-expanded={traceOpen}
                onClick={() => setTraceOpen(!traceOpen)}
                className="-ml-2 px-2"
              >
                How this was found
              </Button>
              {traceOpen && (
                <div className="mt-2">
                  <Trace run={run} turn={turn} />
                </div>
              )}
            </div>
          )}
        </div>

        {!phone && (
          <div
            ref={evidence}
            // The sheet is short enough that, at 1280x800, the marked sentence, its label and
            // the trace's heading all show in the first view.
            className="min-h-0 min-w-0 overflow-y-auto border-t bg-tint py-4 pr-4 [--sheet-max:max(18rem,calc(100dvh-23rem))] lg:border-t-0 lg:border-l xl:pr-6"
          >
            {exhibit !== null ? (
              <Sheet key={run.id} turn={turn} selected={exhibit} onSelect={setSelected} />
            ) : (
              <section
                aria-label="Evidence"
                className="ml-4 min-h-40 border bg-white px-5 py-5 sm:px-7"
              >
                <h2 className="border-b pb-2.5 font-semibold">Exhibits</h2>
                <p className="mt-4 text-muted">
                  {running(turn)
                    ? 'Exhibits appear when the answer is finished.'
                    : 'This answer has no exhibit.'}
                </p>
              </section>
            )}
            {wide && (
              // In line with the sheet's left edge.
              <div className={cn('mt-4', exhibit !== null ? 'ml-[3.25rem]' : 'ml-4')}>
                <h2 className="mb-3 font-semibold">How this answer was found</h2>
                <Trace run={run} turn={turn} />
              </div>
            )}
          </div>
        )}
      </div>

      <p className="mt-2 text-xs text-muted">
        Passages: HTTPX documentation, © Encode OSS Ltd, under the{' '}
        <a href="/licenses/httpx.txt" className="text-blue underline">
          BSD-3-Clause licence
        </a>
        .
      </p>

      {phone && (
        <Drawer
          side="bottom"
          label="Exhibit"
          open={inSheet}
          onClose={() => setSheetOpen(false)}
          initialFocus='[role="tab"][aria-selected="true"]'
          returnFocus={() => opener.current}
        >
          {inSheet && (
            <div className="flex min-h-0 flex-col pt-2">
              <Sheet
                turn={turn}
                selected={exhibit}
                onSelect={setSelected}
                onClose={() => setSheetOpen(false)}
                inDrawer
              />
            </div>
          )}
        </Drawer>
      )}
    </section>
  )
}
