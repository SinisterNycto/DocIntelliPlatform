import type { Schema } from '@/api/client'
import { exhibitAddress, exhibitTitle } from './exhibitTitle'

export type ExhibitListProps = {
  citations: Schema['CitationOut'][]
  /** Passages already in hand: they give the section of a citation that has none. */
  passages?: Partial<Pick<Schema['PassageOut'], 'chunk_id' | 'heading_path'>>[]
  active: number | null
  onOpen: (n: number) => void
}

/** The sources under an answer, in the order it first cites them: a chip each. */
export function ExhibitList({ citations, passages = [], active, onOpen }: ExhibitListProps) {
  if (citations.length === 0) return null
  const sectionOf = ({ chunk_id, heading_path }: Schema['CitationOut']) =>
    // `?.`: the landing's recorded answers were made before citations kept a section.
    heading_path?.length
      ? heading_path
      : (passages.find((passage) => passage.chunk_id === chunk_id)?.heading_path ?? [])
  return (
    <ol aria-label="Sources cited" className="flex flex-wrap gap-2.5">
      {citations.map((citation) => {
        const { n, label, page } = citation
        const section = sectionOf(citation)
        const above = section.slice(0, -1)
        return (
          <li key={n} className="flex max-w-full">
            <button
              type="button"
              aria-pressed={active === n}
              onClick={() => onOpen(n)}
              className="group flex min-h-10 max-w-80 items-center gap-2.5 rounded-xl py-2 pr-3.5 pl-2.5 text-left leading-snug shadow-[inset_0_0_0_1px_var(--color-line)] transition-[background-color,box-shadow] duration-150 hover:bg-page aria-pressed:bg-chip aria-pressed:shadow-[inset_0_0_0_1.5px_var(--color-blue)] pointer-coarse:min-h-11"
            >
              <span className="number group-aria-pressed:bg-blue group-aria-pressed:text-white">
                <span className="sr-only">Source</span> {n}
              </span>
              <span className="min-w-0 wrap-anywhere">
                <span className="block font-bold" title={exhibitAddress(label, page)}>
                  {exhibitTitle(label, page)}
                  {page ? ` · p. ${page}` : null}
                </span>
                {section.length > 0 && (
                  // Drawn as the nearest heading; the rest is read out and shown on hover.
                  <span className="block text-[0.78rem] text-muted" title={section.join(' › ')}>
                    {above.length > 0 && <span className="sr-only">{above.join(' › ')} ›</span>}
                    {above.length > 0 && ' '}
                    {section.at(-1)}
                  </span>
                )}
              </span>
            </button>
          </li>
        )
      })}
    </ol>
  )
}
