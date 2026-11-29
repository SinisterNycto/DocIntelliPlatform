import { createContext, useContext, useMemo } from 'react'
import type { Components } from 'react-markdown'
import type { Schema } from '@/api/client'
import { cn } from '@/ui/cn'
import { Markdown } from './Markdown'
import { remarkExhibitMarkers, remarkNoDefinitions } from './markers'

export type AnswerTextProps = {
  content: string
  citations: Schema['CitationOut'][]
  active: number | null
  onOpen: (n: number) => void
}

const Markers = createContext<Pick<AnswerTextProps, 'active' | 'onOpen'>>({
  active: null,
  onOpen: () => {},
})

// Defined once: a component made during render would be a new type each time, and the
// button would be replaced (losing focus) whenever the answer re-rendered.
const Span: Components['span'] = function Span({ node, children, ...props }) {
  const { active, onOpen } = useContext(Markers)
  const value = node?.properties.dataExhibit
  if (value === undefined) return <span {...props}>{children}</span>
  const n = Number(value)
  // A bare number cannot be the subject of a sentence, so it is named there.
  const opens = node?.properties.dataOpens !== undefined
  return (
    <button
      type="button"
      data-exhibit={n}
      aria-label={`Source ${n}`}
      aria-pressed={active === n}
      onClick={() => onOpen(n)}
      // The ::after makes the target bigger than the drawn box.
      className={cn(
        'relative mx-0.5 inline-flex h-[1.1875rem] min-w-[1.1875rem] items-center justify-center rounded-[5px] bg-wash px-1 align-[0.1em] font-sans text-[0.6875rem] leading-none font-extrabold whitespace-nowrap text-blue transition-colors duration-150 after:absolute after:-inset-0.5 hover:bg-mark aria-pressed:bg-blue aria-pressed:text-white pointer-coarse:after:-inset-2',
        opens && 'ml-0 px-1.5',
      )}
    >
      {opens ? `Source ${n}` : n}
    </button>
  )
}

const components: Components = { span: Span }

/** An answer's markdown; each cited `[n]` is a button that opens source n. */
export function AnswerText({ content, citations, active, onOpen }: AnswerTextProps) {
  const numbers = useMemo(() => new Set(citations.map((c) => c.n)), [citations])
  // Parsed only when the answer changes: a streaming reply re-renders the page for every
  // token, and the earlier answers on it need not be read again. The buttons still follow
  // `active` and `onOpen` through the context.
  const body = useMemo(
    () => (
      <Markdown
        source={content}
        plugins={[remarkNoDefinitions, [remarkExhibitMarkers, { numbers }]]}
        components={components}
        className="max-w-[62ch] text-[0.96875rem] leading-[1.7]"
      />
    ),
    [content, numbers],
  )
  return <Markers value={{ active, onOpen }}>{body}</Markers>
}
