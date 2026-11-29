import type { Components } from 'react-markdown'
import { cn } from '@/ui/cn'
import { Markdown } from './Markdown'
import { remarkMarkRange } from './remarkPassage'
import type { Range } from './text'

const asText: Components = { a: ({ children }) => <span>{children}</span> }

/** Quoted source text, with `range` (offsets into `text`) marked. */
export function Passage({
  text,
  range,
  className,
  plainLinks = false,
}: {
  text: string
  range: Range | null
  className?: string
  /** Show the text's links as words, for a page that should not lead readers away. */
  plainLinks?: boolean
}) {
  return (
    <Markdown
      source={text}
      plugins={[[remarkMarkRange, { range }]]}
      components={plainLinks ? asText : undefined}
      className={cn('font-serif text-[1.0625rem] leading-[1.7] sm:text-lg', className)}
    />
  )
}
