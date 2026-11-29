import { X } from 'lucide-react'
import {
  useEffect,
  useId,
  useLayoutEffect,
  useMemo,
  useRef,
  useState,
  type KeyboardEvent,
  type ReactNode,
} from 'react'
import { Button } from '@/ui/Button'
import { cn } from '@/ui/cn'
import { Notice } from '@/ui/Notice'
import { Skeleton } from '@/ui/Skeleton'
import { closestSentence } from './closestSentence'
import { exhibitAddress, exhibitTitle } from './exhibitTitle'
import { Passage } from './Passage'
import { scrollToMark } from './scrollToMark'

export type Exhibit = {
  n: number
  label: string
  url: string | null
  page: number | null
  headingPath: string[]
  text: string
  /** False when the document was re-ingested since the answer. */
  active: boolean
}

export type ExhibitSheetProps = {
  numbers: number[]
  selected: number
  /** Ignored unless it is the selected number and `status` is ready. */
  exhibit: Exhibit | null
  /** The answer's sentence that carries the selected marker (`claimBefore`). */
  claim: string
  status: 'ready' | 'loading' | 'gone'
  /** Why the passage could not be read; shown in its place. */
  failure?: ReactNode
  onSelect: (n: number) => void
  /** For the phone's bottom sheet: it adds Close, and the sheet is not drawn as a card. */
  onClose?: () => void
}

const STEPS: Record<string, number> = { ArrowDown: 1, ArrowRight: 1, ArrowUp: -1, ArrowLeft: -1 }

function Quoted({ exhibit, claim }: { exhibit: Exhibit; claim: string }) {
  const range = useMemo(() => closestSentence(claim, exhibit.text), [claim, exhibit.text])
  // The caption says what was rendered, not what was asked for.
  const quote = useRef<HTMLDivElement>(null)
  const [marked, setMarked] = useState(false)
  useLayoutEffect(() => {
    setMarked(quote.current?.querySelector('mark') != null)
  }, [range, exhibit.text])
  const url = exhibit.url && /^https?:\/\//i.test(exhibit.url) ? exhibit.url : null
  return (
    <>
      {!exhibit.active && (
        <div className="mt-3">
          <Notice tone="warn" title="This source has changed since the answer">
            Below is the older text the answer was based on.
          </Notice>
        </div>
      )}
      <div ref={quote} className="mt-3.5">
        <Passage
          text={exhibit.text}
          range={range}
          className="passage text-[0.96875rem] leading-[1.65] sm:text-[0.96875rem]"
        />
      </div>
      {/* Stays at the bottom edge of the box the passage scrolls in. */}
      <div
        data-foot=""
        className="sticky bottom-0 mt-3 flex flex-wrap items-center justify-between gap-x-4 gap-y-1 border-t border-faint bg-white py-3 text-[0.78rem]"
      >
        <p className="text-muted">
          {marked ? 'Closest matching sentence marked' : 'No single sentence stands out'}
        </p>
        {url && (
          <a
            href={url}
            target="_blank"
            rel="noreferrer noopener"
            className="font-bold text-blue hover:underline pointer-coarse:-my-3 pointer-coarse:py-3"
          >
            Open original
          </a>
        )}
      </div>
    </>
  )
}

/**
 * The evidence for one answer: the quoted passage as a page, with a numbered button per source.
 * It takes its data as props, so the public pages can use it without the API.
 */
export function ExhibitSheet({
  numbers,
  selected,
  exhibit,
  claim,
  status,
  failure,
  onSelect,
  onClose,
}: ExhibitSheetProps) {
  const id = useId()
  const tabId = (n: number) => `${id}tab-${n}`
  const panelId = `${id}panel`
  const shown = status === 'ready' && exhibit?.n === selected ? exhibit : null
  const where = shown
    ? [shown.headingPath.join(' › '), shown.page ? `p. ${shown.page}` : '']
        .filter(Boolean)
        .join(' · ')
    : ''

  // Another source is read from its top.
  const panel = useRef<HTMLDivElement>(null)
  useLayoutEffect(() => {
    if (panel.current) panel.current.scrollTop = 0
  }, [selected])

  // Then from the marked sentence, if that is further down than the box shows.
  const text = shown?.text
  useEffect(() => {
    let dropped = false
    const open = () => {
      const box = panel.current
      if (!box || dropped) return
      // The label covers the box's bottom edge, 44 px of it unless it wraps.
      const foot = box.querySelector<HTMLElement>('[data-foot]')?.offsetHeight || 44
      scrollToMark(box, 2, foot)
    }
    // A frame later: a drawer opens in an effect, and has no size before that.
    const frame = requestAnimationFrame(() => {
      // Laid out now, which asks for the serif; lines move when it arrives, so wait for it.
      void panel.current?.offsetHeight
      if (document.fonts?.status === 'loading') void document.fonts.ready.then(open)
      else open()
    })
    return () => {
      dropped = true
      cancelAnimationFrame(frame)
    }
  }, [selected, text, claim])

  const onKeyDown = (event: KeyboardEvent<HTMLDivElement>) => {
    const index = numbers.indexOf(selected)
    let next: number
    if (event.key === 'Home') next = 0
    else if (event.key === 'End') next = numbers.length - 1
    else if (event.key in STEPS) {
      next = (index + STEPS[event.key] + numbers.length) % numbers.length
    } else return
    event.preventDefault()
    onSelect(numbers[next])
    event.currentTarget.querySelectorAll<HTMLElement>('[role="tab"]')[next]?.focus()
  }

  return (
    <section
      aria-label="Evidence"
      // As a card it is as tall as its passage, down to what a short window can still show.
      className={cn('flex flex-col', onClose ? 'min-h-0 flex-1' : 'card min-h-64')}
    >
      {/* Outside the box that scrolls: the name and numbers stay however long the passage. */}
      <div className="shrink-0 px-5 pt-5">
        <div className="flex flex-wrap items-start justify-between gap-x-3 gap-y-3 border-b border-faint pb-3.5">
          <div className="min-w-0 flex-1 basis-36">
            <h2
              title={shown ? exhibitAddress(shown.label, shown.page) : undefined}
              className="text-[0.9375rem] font-extrabold wrap-anywhere"
            >
              {shown ? (
                <>
                  <span className="sr-only">Source {selected} ·</span>{' '}
                  {exhibitTitle(shown.label, shown.page)}
                </>
              ) : (
                `Source ${selected}`
              )}
            </h2>
            {where && <p className="text-[0.78rem] text-muted wrap-anywhere">{where}</p>}
          </div>
          {onClose && (
            <Button
              type="button"
              variant="quiet"
              aria-label="Close"
              onClick={onClose}
              className="-mt-2 -mr-2.5 w-10 shrink-0 px-0 text-muted pointer-coarse:w-11"
            >
              <X aria-hidden="true" className="size-5" />
            </Button>
          )}
          <div
            role="tablist"
            aria-label="Sources"
            aria-orientation="horizontal"
            onKeyDown={onKeyDown}
            className={cn('flex flex-wrap gap-1.5', onClose && 'basis-full')}
          >
            {numbers.map((n) => (
              <button
                key={n}
                type="button"
                role="tab"
                id={tabId(n)}
                aria-label={`Source ${n}`}
                aria-selected={n === selected}
                aria-controls={panelId}
                tabIndex={n === selected ? 0 : -1}
                onClick={() => onSelect(n)}
                className="grid size-7 place-items-center rounded-[7px] text-[0.78rem] font-extrabold text-blue shadow-[inset_0_0_0_1.5px_var(--color-blue)] transition-colors duration-150 hover:bg-wash aria-selected:bg-blue aria-selected:text-white pointer-coarse:size-11"
              >
                {n}
              </button>
            ))}
          </div>
        </div>
      </div>
      <div
        ref={panel}
        role="tabpanel"
        id={panelId}
        aria-labelledby={tabId(selected)}
        tabIndex={0}
        // The room below keeps what takes focus out from under the label.
        className="min-h-0 flex-auto scroll-pb-12 overflow-y-auto rounded-b-2xl px-5 focus-visible:-outline-offset-2"
      >
        {failure ? (
          <div className="my-4">{failure}</div>
        ) : status === 'gone' ? (
          <div className="my-4">
            <Notice tone="info" title="This source has since been removed">
              Its passage can no longer be shown.
            </Notice>
          </div>
        ) : shown ? (
          <Quoted exhibit={shown} claim={claim} />
        ) : (
          <div role="status" className="my-4 space-y-3">
            <span className="sr-only">Loading the passage</span>
            <Skeleton className="w-2/5" />
            <Skeleton />
            <Skeleton />
            <Skeleton className="w-3/4" />
          </div>
        )}
      </div>
    </section>
  )
}
