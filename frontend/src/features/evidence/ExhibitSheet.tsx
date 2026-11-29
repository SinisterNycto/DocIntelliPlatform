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
  onClose?: () => void
  /** `top`: the numbers run across, and the sheet scrolls inside a box of limited height. */
  tabs?: 'side' | 'top'
  /**
   * With tabs at the side: the passage scrolls in its own box, so what is below stays near.
   * The box's height is `--sheet-max`, where whoever places the sheet sets it.
   */
  bounded?: boolean
}

const STEPS: Record<string, number> = { ArrowDown: 1, ArrowRight: 1, ArrowUp: -1, ArrowLeft: -1 }

function Quoted({
  exhibit,
  claim,
  scrolls,
}: {
  exhibit: Exhibit
  claim: string
  /** The panel scrolls by itself, so the label stays at its bottom edge. */
  scrolls: boolean
}) {
  const range = useMemo(() => closestSentence(claim, exhibit.text), [claim, exhibit.text])
  // The caption says what was rendered, not what was asked for.
  const quote = useRef<HTMLDivElement>(null)
  const [marked, setMarked] = useState(false)
  useLayoutEffect(() => {
    setMarked(quote.current?.querySelector('mark') != null)
  }, [range, exhibit.text])
  return (
    <>
      {!exhibit.active && (
        <div className="mt-3">
          <Notice tone="warn" title="This source has changed since the answer">
            Below is the older text the answer was based on.
          </Notice>
        </div>
      )}
      <div ref={quote} className="mt-4">
        <Passage text={exhibit.text} range={range} />
      </div>
      <p
        data-foot=""
        className={cn(
          'text-xs text-muted',
          scrolls ? 'sticky bottom-0 mt-1 bg-white pt-3 pb-4' : 'mt-4',
        )}
      >
        {marked
          ? 'Marked: closest matching sentence'
          : 'No single sentence stands out. Read the whole passage.'}
      </p>
    </>
  )
}

/**
 * The evidence for one answer: a numbered tab per exhibit beside the quoted passage.
 * It takes its data as props, so the public replay can use it without the API.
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
  tabs = 'side',
  bounded = false,
}: ExhibitSheetProps) {
  const top = tabs === 'top'
  const scrolls = top || bounded
  const id = useId()
  const tabId = (n: number) => `${id}tab-${n}`
  const panelId = `${id}panel`
  const shown = status === 'ready' && exhibit?.n === selected ? exhibit : null
  const url = shown?.url && /^https?:\/\//i.test(shown.url) ? shown.url : null
  const where = shown
    ? [shown.headingPath.join(' › '), shown.page ? `p. ${shown.page}` : '']
        .filter(Boolean)
        .join(' · ')
    : ''
  const heading = useRef<HTMLDivElement>(null)

  // Another exhibit is read from its top, where the panel scrolls by itself.
  const panel = useRef<HTMLDivElement>(null)
  const [scrolled, setScrolled] = useState(false)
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
      // 2 px keep the line above under the heading. The label covers the box's bottom edge,
      // 44 px of it unless it wraps.
      const foot = box.querySelector<HTMLElement>('[data-foot]')?.offsetHeight || 44
      scrollToMark(box, (heading.current?.offsetHeight ?? 0) + 2, foot)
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
      className={
        top ? 'flex min-h-0 flex-col' : 'grid grid-cols-[3.25rem_minmax(0,1fr)] items-start'
      }
    >
      <div
        role="tablist"
        aria-label="Exhibits"
        aria-orientation={top ? 'horizontal' : 'vertical'}
        onKeyDown={onKeyDown}
        className={
          top
            ? // Overlaps the sheet's top border by 1px, so the open number joins the sheet.
              'relative z-10 -mb-px flex shrink-0 gap-1.5 overflow-x-auto px-4 pt-1'
            : 'flex flex-col items-stretch gap-1.5 pt-11'
        }
      >
        {numbers.map((n) => (
          <button
            key={n}
            type="button"
            role="tab"
            id={tabId(n)}
            aria-label={`Exhibit ${n}`}
            aria-selected={n === selected}
            aria-controls={panelId}
            tabIndex={n === selected ? 0 : -1}
            onClick={() => onSelect(n)}
            className={cn(
              'font-bold',
              top
                ? 'h-11 w-14 shrink-0 rounded-t-md border focus-visible:-outline-offset-4'
                : 'relative h-14 rounded-l-md border border-r-0 transition-[margin,background-color] duration-150',
              top &&
                (n === selected
                  ? 'border-b-white bg-white text-blue shadow-[inset_0_4px_var(--color-blue)]'
                  : 'border-transparent border-b-line bg-line text-ink'),
              !top &&
                (n === selected
                  ? // Joined to the sheet: it covers the sheet's left border.
                    'z-10 -mr-px ml-1 bg-white text-blue shadow-[inset_4px_0_var(--color-blue)]'
                  : 'ml-3 border-transparent bg-line text-ink hover:ml-2'),
            )}
          >
            {n}
          </button>
        ))}
      </div>
      <div
        ref={panel}
        role="tabpanel"
        id={panelId}
        aria-labelledby={tabId(selected)}
        tabIndex={0}
        onScroll={(event) => setScrolled(event.currentTarget.scrollTop > 0)}
        className={cn(
          'min-w-0 bg-white px-4 sm:px-7',
          // What takes focus is not left under the heading or the label.
          scrolls && 'scroll-pt-20 scroll-pb-12',
          top
            ? 'min-h-0 overflow-y-auto border-t focus-visible:-outline-offset-2'
            : 'min-h-64 border',
          !top &&
            (bounded
              ? 'max-h-[var(--sheet-max,max(22rem,64dvh))] overflow-y-auto'
              : 'py-5 sm:py-6'),
        )}
      >
        <div
          ref={heading}
          data-scrolled={scrolls && scrolled ? '' : undefined}
          className={cn(
            // The number, name, place and Close stay in reach however long the passage is,
            // with a rule under them while it runs beneath.
            scrolls &&
              'sticky top-0 z-10 border-b border-transparent bg-white pb-2 data-scrolled:border-line',
            top && 'pt-4',
            !top && bounded && 'pt-5 sm:pt-6',
          )}
        >
          <div className="flex items-start gap-3 border-b pb-2.5">
            <h2
              title={shown ? exhibitAddress(shown.label, shown.page) : undefined}
              className="min-w-0 flex-1 font-semibold wrap-anywhere"
            >
              Exhibit {selected}
              {shown && ` · ${exhibitTitle(shown.label, shown.page)}`}
            </h2>
            {url && (
              <a
                href={url}
                target="_blank"
                rel="noreferrer noopener"
                className="-my-1 shrink-0 py-1 text-xs text-blue underline pointer-coarse:-my-3.5 pointer-coarse:py-3.5"
              >
                Open original
              </a>
            )}
            {onClose && (
              <Button
                type="button"
                variant="quiet"
                aria-label="Close"
                onClick={onClose}
                className="-my-2 -mr-2 w-10 shrink-0 px-0 text-muted pointer-coarse:w-11"
              >
                <X aria-hidden="true" className="size-5" />
              </Button>
            )}
          </div>
          {where && <p className="mt-2 text-xs wrap-anywhere">{where}</p>}
        </div>
        {failure ? (
          <div className="mt-4">{failure}</div>
        ) : status === 'gone' ? (
          <div className="mt-4">
            <Notice tone="info" title="This source has since been removed">
              Its passage can no longer be shown.
            </Notice>
          </div>
        ) : shown ? (
          <Quoted exhibit={shown} claim={claim} scrolls={scrolls} />
        ) : (
          <div role="status" className="mt-4 space-y-3">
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
