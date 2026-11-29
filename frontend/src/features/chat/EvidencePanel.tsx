// The exhibit sheet for one answer: finds each passage in what the stream sent, or asks the
// API for it.
import { useMemo } from 'react'
import type { Schema } from '@/api/client'
import { ApiError } from '@/api/errors'
import { useChunk } from '@/api/queries'
import { ExhibitSheet } from '@/features/evidence/ExhibitSheet'
import { claimBefore } from '@/features/evidence/markers'
import { LoadFailure } from '@/ui/ListState'

export type EvidencePanelProps = {
  content: string
  /** At least one. */
  citations: Schema['CitationOut'][]
  /** From the stream, for an answer written here; else empty. */
  passages: Schema['PassageOut'][]
  selected: number
  onSelect: (n: number) => void
  /** For the phone's bottom sheet. */
  onClose?: () => void
  tabs?: 'side' | 'top'
  bounded?: boolean
}

export function EvidencePanel({
  content,
  citations,
  passages,
  selected,
  onSelect,
  onClose,
  tabs,
  bounded,
}: EvidencePanelProps) {
  const citation = citations.find((c) => c.n === selected) ?? citations[0]
  const { n, chunk_id, label, url, page } = citation
  const streamed = passages.find((p) => p.chunk_id === chunk_id)
  const chunk = useChunk(streamed ? null : chunk_id)
  const gone = !streamed && chunk.error instanceof ApiError && chunk.error.status === 404
  const source = streamed ? { ...streamed, active: true } : chunk.data
  // Parses the answer, which the page would otherwise repeat for every streamed token.
  const claim = useMemo(() => claimBefore(content, n), [content, n])

  return (
    <ExhibitSheet
      numbers={citations.map((c) => c.n)}
      selected={n}
      claim={claim}
      status={gone ? 'gone' : source ? 'ready' : 'loading'}
      failure={
        !source &&
        !gone &&
        chunk.error && (
          <LoadFailure
            error={chunk.error}
            retrying={chunk.isFetching}
            onRetry={() => void chunk.refetch()}
          />
        )
      }
      exhibit={
        source
          ? {
              n,
              label,
              url: url ?? null,
              page: page ?? null,
              headingPath: source.heading_path,
              text: source.text,
              active: source.active,
            }
          : null
      }
      onSelect={onSelect}
      onClose={onClose}
      tabs={tabs}
      bounded={bounded}
    />
  )
}
