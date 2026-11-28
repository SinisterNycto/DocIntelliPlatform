import { X } from 'lucide-react'
import {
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
import { exhibitTitle } from './exhibitTitle'
import { Passage } from './Passage'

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
  const where = [exhibit.headingPath.join(' › '), exhibit.page ? `p. ${exhibit.page}` : '']
    .filter(Boolean)
    .join(' · ')
  return (
    <>
      {where && <p className="mt-2 text-xs wrap-anywhere">{where}</p>}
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
      <p className="mt-4 text-xs text-muted">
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
}: ExhibitSheetProps) {
  const id = useId()
  const tabId = (n: number) => `${id}tab-${n}`
  const panelId = `${id}panel`
  const shown = status === 'ready' && exhibit?.n === selected ? exhibit : null
  const url = shown?.url && /^https?:\/\//i.test(shown.url) ? shown.url : null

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
    <section aria-label="Evidence" className="grid grid-cols-[3.25rem_minmax(0,1fr)] items-start">
      <div
        role="tablist"
        aria-label="Exhibits"
        aria-orientation="vertical"
        onKeyDown={onKeyDown}
        className="flex flex-col items-stretch gap-1.5 pt-11"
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
              'relative h-14 rounded-l-md border border-r-0 font-bold transition-[margin,background-color] duration-150',
              n === selected
                ? // Joined to the sheet: it covers the sheet's left border.
                  'z-10 -mr-px ml-1 bg-white text-blue shadow-[inset_4px_0_var(--color-blue)]'
                : 'ml-3 border-transparent bg-line text-ink hover:ml-2',
            )}
          >
            {n}
          </button>
        ))}
      </div>
      <div
        role="tabpanel"
        id={panelId}
        aria-labelledby={tabId(selected)}
        tabIndex={0}
        className="min-h-64 min-w-0 border bg-white px-4 py-5 sm:px-7 sm:py-6"
      >
        <div className="flex items-start gap-3 border-b pb-2.5">
          <h2 className="min-w-0 flex-1 font-semibold wrap-anywhere">
            Exhibit {selected}
            {shown && ` · ${exhibitTitle(shown.label, shown.page)}`}
          </h2>
          {url && (
            <a
              href={url}
              target="_blank"
              rel="noreferrer noopener"
              className="-my-1 shrink-0 py-1 text-xs text-blue underline"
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
        {failure ? (
          <div className="mt-4">{failure}</div>
        ) : status === 'gone' ? (
          <div className="mt-4">
            <Notice tone="info" title="This source has since been removed">
              Its passage can no longer be shown.
            </Notice>
          </div>
        ) : shown ? (
          <Quoted exhibit={shown} claim={claim} />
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
