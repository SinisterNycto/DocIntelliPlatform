// The landing page's first screen: a recorded answer beside the passage it cites, with a
// thread from the number to the marked sentence. Public: no request, Clerk or API client.
import { useEffect, useLayoutEffect, useMemo, useRef, useState } from 'react'
import { AnswerText } from '@/features/evidence/AnswerText'
import { closestSentence } from '@/features/evidence/closestSentence'
import { exhibitTitle } from '@/features/evidence/exhibitTitle'
import { claimBefore } from '@/features/evidence/markers'
import { Passage } from '@/features/evidence/Passage'
import { scrollToMark } from '@/features/evidence/scrollToMark'
import { finalTurn, recordedRuns } from './recording'

const [run] = recordedRuns
const turn = finalTurn(run)

// One move by itself, finished within five seconds, then the page is still.
const MOVE_AFTER_MS = 4000

// From here the answer and the page stand side by side, and the thread is drawn.
const SIDE_BY_SIDE = '(min-width: 64rem)'

const reducedMotion = () => window.matchMedia?.('(prefers-reduced-motion: reduce)').matches ?? false

function pageFor(n: number) {
  const citation = turn.citations.find((c) => c.n === n)!
  const passage = turn.passages.find((p) => p.chunk_id === citation.chunk_id)!
  return {
    title: exhibitTitle(citation.label, citation.page),
    section: passage.heading_path.join(' › '),
    text: passage.text,
    range: closestSentence(claimBefore(turn.content, n), passage.text),
  }
}

/**
 * From under the number, along the foot of its line to the edge of the answer, then across
 * to the left of the marked sentence: it never runs through the words. In `root`'s pixels.
 * None while the sentence is scrolled out of `box`: it would point at nothing.
 */
function threadPath(root: HTMLElement, box: HTMLElement, n: number) {
  if (!window.matchMedia?.(SIDE_BY_SIDE).matches) return null
  const button = root.querySelector(`button[data-exhibit="${n}"]`)
  const answer = button?.closest('.markdown')?.getBoundingClientRect()
  const from = button?.getBoundingClientRect()
  const to = root.querySelector('mark')?.getClientRects?.()[0]
  if (!from || !answer || !to) return null
  const shown = box.getBoundingClientRect()
  const middle = to.top + to.height / 2
  if (middle < shown.top || middle > shown.bottom) return null
  const origin = root.getBoundingClientRect()
  const x1 = from.left + from.width / 2 - origin.left
  const y1 = from.bottom - origin.top
  const foot = y1 + 6
  const edge = Math.max(answer.right - origin.left, x1 + 12)
  const x2 = to.left - origin.left - 10
  const y2 = to.top + to.height / 2 - origin.top
  const bend = (x2 - edge) * 0.6
  const d = `M${x1},${y1} Q${x1},${foot} ${x1 + 8},${foot} H${edge} C${edge + bend},${foot} ${x2 - bend},${y2} ${x2},${y2}`
  return { d, x: x2, y: y2 }
}

export function Thread({
  children,
  after,
}: {
  /** Above the question, and below the answer, in the same column. */
  children?: React.ReactNode
  after?: React.ReactNode
}) {
  const [selected, setSelected] = useState(turn.citations[0].n)
  const [picked, setPicked] = useState(false)
  const [still] = useState(reducedMotion)
  const [thread, setThread] = useState<ReturnType<typeof threadPath>>(null)
  const root = useRef<HTMLDivElement>(null)
  const body = useRef<HTMLDivElement>(null)
  const sheet = useRef<HTMLElement>(null)
  const page = useMemo(() => pageFor(selected), [selected])

  useEffect(() => {
    const next = turn.citations[1]?.n
    if (still || picked || next === undefined) return
    const timer = setTimeout(() => setSelected(next), MOVE_AFTER_MS)
    return () => clearTimeout(timer)
  }, [still, picked])

  useLayoutEffect(() => {
    const box = body.current
    if (!box || !root.current) return
    box.scrollTop = 0
    scrollToMark(box, 0, 0)
    const draw = () => root.current && setThread(threadPath(root.current, box, selected))
    draw()
    // Again once the fonts have moved the lines, and whenever the layout changes.
    void document.fonts?.ready.then(draw)
    window.addEventListener('resize', draw)
    box.addEventListener('scroll', draw)
    return () => {
      window.removeEventListener('resize', draw)
      box.removeEventListener('scroll', draw)
    }
  }, [selected])

  const open = (n: number) => {
    setPicked(true)
    setSelected(n)
    // Under the answer on a narrow screen, it would change unseen.
    sheet.current?.scrollIntoView?.({ block: 'nearest' })
  }

  return (
    <div
      ref={root}
      className="relative grid gap-10 lg:grid-cols-2 lg:items-center lg:gap-14 xl:grid-cols-[minmax(0,1fr)_30rem] xl:gap-16"
    >
      <section aria-label="Recorded answer" className="min-w-0">
        {children}
        <p className="mt-8 inline-block rounded-xl rounded-bl-sm bg-white px-4 py-2.5 text-base font-bold text-ink">
          {run.question}
        </p>
        <div className="hero-answer mt-5">
          <AnswerText
            content={turn.content}
            citations={turn.citations}
            active={selected}
            onOpen={open}
          />
        </div>
        <p className="mt-6 text-sm font-semibold text-white/85">
          Pick a number to read the passage it came from.
        </p>
        {after}
      </section>

      <div className="relative min-w-0 lg:mt-4">
        <section
          ref={sheet}
          aria-label="Evidence"
          className="hero-page relative flex max-h-[30rem] flex-col rounded-2xl bg-white px-6 py-7 text-ink shadow-2xl lg:h-[34rem] lg:max-h-none lg:-rotate-1 lg:px-8 lg:py-7"
        >
          <div className="flex items-start justify-between gap-4">
            <h2 className="min-w-0 text-lg font-extrabold wrap-anywhere">{page.title}</h2>
            <div className="flex shrink-0 gap-1.5">
              {turn.citations.map(({ n }) => (
                <button
                  key={n}
                  type="button"
                  aria-label={`Read passage ${n}`}
                  aria-pressed={selected === n}
                  onClick={() => open(n)}
                  className="grid size-8 place-items-center rounded-md border border-blue text-sm font-extrabold text-blue hover:bg-mark aria-pressed:bg-blue aria-pressed:text-white pointer-coarse:size-11"
                >
                  {n}
                </button>
              ))}
            </div>
          </div>
          <p className="mt-1 border-b pb-4 text-sm text-muted">{page.section}</p>
          <div
            ref={body}
            tabIndex={0}
            role="group"
            aria-label="Passage"
            key={selected}
            className="min-h-0 flex-1 overflow-y-auto py-5"
          >
            <Passage text={page.text} range={page.range} plainLinks />
          </div>
          <p className="border-t pt-3 text-sm text-muted">
            {page.range ? 'Closest matching sentence marked' : 'No single sentence stands out'}
          </p>
        </section>
      </div>

      {thread && (
        <svg
          aria-hidden="true"
          className="thread pointer-events-none absolute inset-0 z-10 size-full overflow-visible"
        >
          <path key={selected} d={thread.d} pathLength={1} />
          <circle cx={thread.x} cy={thread.y} r={6} />
        </svg>
      )}
    </div>
  )
}
