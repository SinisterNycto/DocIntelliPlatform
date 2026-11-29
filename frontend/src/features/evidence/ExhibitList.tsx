import type { Schema } from '@/api/client'
import { exhibitAddress, exhibitTitle } from './exhibitTitle'

export type ExhibitListProps = {
  citations: Schema['CitationOut'][]
  /** Passages already in hand: they give the section of a citation that has none. */
  passages?: Partial<Pick<Schema['PassageOut'], 'chunk_id' | 'heading_path'>>[]
  active: number | null
  onOpen: (n: number) => void
}

/** The exhibits under an answer, in the order it first cites them. */
export function ExhibitList({ citations, passages = [], active, onOpen }: ExhibitListProps) {
  if (citations.length === 0) return null
  const sectionOf = ({ chunk_id, heading_path }: Schema['CitationOut']) =>
    // `?.`: the landing's recorded answers were made before citations kept a section.
    (heading_path?.length
      ? heading_path
      : passages.find((passage) => passage.chunk_id === chunk_id)?.heading_path
    )?.join(' › ')
  return (
    <ol aria-label="Exhibits cited" className="border-t-2 border-ink">
      {citations.map((citation) => {
        const { n, label, page } = citation
        const section = sectionOf(citation)
        return (
          <li key={n} className="border-b">
            <button
              type="button"
              aria-pressed={active === n}
              onClick={() => onOpen(n)}
              className="grid min-h-10 w-full grid-cols-[5.5rem_minmax(0,1fr)] items-baseline gap-x-2 px-2 py-2 text-left transition-colors duration-150 hover:bg-tint aria-pressed:bg-tint pointer-coarse:min-h-11"
            >
              <span className="font-bold text-blue">Exhibit {n}</span>
              <span className="wrap-anywhere" title={exhibitAddress(label, page)}>
                {exhibitTitle(label, page)}
                {page ? ` · p. ${page}` : null}
                {section && <span className="block text-sm text-muted">{section}</span>}
              </span>
            </button>
          </li>
        )
      })}
    </ol>
  )
}
