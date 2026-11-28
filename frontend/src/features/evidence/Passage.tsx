import { Markdown } from './Markdown'
import { remarkMarkRange } from './remarkPassage'
import type { Range } from './text'

/** Quoted source text, with `range` (offsets into `text`) marked. */
export function Passage({ text, range }: { text: string; range: Range | null }) {
  return (
    <Markdown
      source={text}
      plugins={[[remarkMarkRange, { range }]]}
      className="font-serif text-[1.0625rem] leading-[1.7] sm:text-lg"
    />
  )
}
