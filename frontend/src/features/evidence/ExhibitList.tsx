import type { Schema } from '@/api/client'
import { exhibitAddress, exhibitTitle } from './exhibitTitle'

export type ExhibitListProps = {
  citations: Schema['CitationOut'][]
  active: number | null
  onOpen: (n: number) => void
}

/** The exhibits under an answer, in the order it first cites them. */
export function ExhibitList({ citations, active, onOpen }: ExhibitListProps) {
  if (citations.length === 0) return null
  return (
    <ol aria-label="Exhibits cited" className="border-t-2 border-ink">
      {citations.map(({ n, label, page }) => (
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
            </span>
          </button>
        </li>
      ))}
    </ol>
  )
}
