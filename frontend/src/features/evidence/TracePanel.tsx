// How one answer was found, from props alone: no API, no Clerk. The public replay on the
// landing page renders it too.
import { useId, useState } from 'react'
import type { Schema } from '@/api/client'
import { Button } from '@/ui/Button'
import { shortLabel } from '@/ui/shortLabel'
import { Skeleton } from '@/ui/Skeleton'

type Trace = Schema['TraceOut']
type Candidate = Schema['TraceCandidateOut']
type Cited = Pick<Schema['CitationOut'], 'n' | 'chunk_id'>

export type TracePanelProps = {
  trace: Trace | null
  /** `gone`: the API no longer has it. `none`: the answer never had one to ask for. */
  status: 'ready' | 'loading' | 'gone' | 'none'
  /** The answer's citations: a candidate among them is named by its exhibit. */
  citations?: Cited[]
}

const STAGES: [keyof Trace['timings'], string][] = [
  ['condense', 'Question rewrite'],
  ['embed', 'Embed'],
  ['dense', 'Dense search'],
  ['lexical', 'BM25 search'],
  ['fuse', 'Fuse'],
  ['fetch', 'Fetch'],
  ['rerank', 'Rerank'],
  ['ttft', 'First token'],
  ['total', 'Total'],
]

function duration(ms: number): string {
  if (ms < 1) return '<1 ms'
  return Math.round(ms) < 1000 ? `${Math.round(ms)} ms` : `${(ms / 1000).toFixed(1)} s`
}

const value = (n: number | null | undefined, digits = 0) => (n == null ? '–' : n.toFixed(digits))

const count = (n: number | null | undefined) => (n == null ? '–' : n.toLocaleString('en-US'))

const COLUMNS: [string, (c: Candidate) => string][] = [
  ['Dense', (c) => value(c.dense_rank)],
  ['BM25', (c) => value(c.lexical_rank)],
  ['Fused', (c) => value(c.fused_score, 3)],
  ['Rerank', (c) => value(c.rerank_score, 2)],
  ['Final', (c) => value(c.final_rank)],
]

function Candidates({ candidates, citations }: { candidates: Candidate[]; citations: Cited[] }) {
  const [all, setAll] = useState(false)
  const id = useId()
  if (candidates.length === 0) {
    return <p className="mt-3">No passage was found for this question.</p>
  }
  const exhibitOf = (candidate: Candidate) =>
    citations.find((citation) => citation.chunk_id === candidate.chunk_id)?.n
  const wasUsed = (candidate: Candidate) =>
    candidate.final_rank != null || exhibitOf(candidate) !== undefined
  // The used ones first, in their final order; the rest as they came.
  const used = candidates
    .filter(wasUsed)
    .sort((a, b) => (a.final_rank ?? Infinity) - (b.final_rank ?? Infinity))
  const rest = candidates.filter((candidate) => !wasUsed(candidate))
  const folds = used.length > 0 && rest.length > 0
  const rows = folds && !all ? used : [...used, ...rest]

  return (
    <>
      {/* Wider than a narrow column: it scrolls in its own box, also by keyboard. */}
      <div
        id={id}
        role="region"
        aria-label="Candidate passages"
        tabIndex={0}
        className="mt-3 overflow-x-auto"
      >
        <table className="w-full border-collapse text-[0.8125rem] leading-snug">
          <thead>
            <tr className="border-b text-muted">
              <th scope="col" className="py-1.5 pr-2 text-left font-medium">
                Passage
              </th>
              {COLUMNS.map(([name]) => (
                <th key={name} scope="col" className="px-1 py-1.5 text-right font-medium">
                  {name}
                </th>
              ))}
            </tr>
          </thead>
          <tbody>
            {rows.map((candidate) => {
              const used = wasUsed(candidate)
              const exhibit = exhibitOf(candidate)
              return (
                <tr key={candidate.chunk_id} className="border-b align-top">
                  <th scope="row" className="py-1.5 pr-2 text-left font-normal">
                    <div className="min-w-24 wrap-anywhere">
                      <span
                        title={candidate.label ?? undefined}
                        className={used ? 'font-semibold' : 'text-muted'}
                      >
                        {candidate.label ? shortLabel(candidate.label) : 'Removed document'}
                      </span>
                      {used && (
                        <span className="ml-1.5 inline-block rounded-sm bg-mark px-1 text-xs whitespace-nowrap">
                          {exhibit === undefined ? 'used' : `Exhibit ${exhibit}`}
                        </span>
                      )}
                    </div>
                  </th>
                  {COLUMNS.map(([name, read]) => (
                    <td key={name} className="px-1 py-1.5 text-right whitespace-nowrap">
                      {read(candidate)}
                    </td>
                  ))}
                </tr>
              )
            })}
          </tbody>
        </table>
      </div>
      {folds && (
        <Button
          type="button"
          variant="quiet"
          aria-expanded={all}
          aria-controls={id}
          onClick={() => setAll(!all)}
          className="mt-1 -ml-2 px-2 text-blue"
        >
          {all ? 'Show used passages only' : `Show all ${candidates.length} candidates`}
        </Button>
      )}
      <p className="mt-2 text-xs text-muted">
        Used passages were given to the model
        {citations.length > 0 && '; those the answer cites are named by their exhibit'}. Dense,
        BM25 and Final are positions (1 is best); Fused and Rerank are scores.
      </p>
    </>
  )
}

function Ready({ trace, citations }: { trace: Trace; citations: Cited[] }) {
  const { models, tokens, timings } = trace
  // What a reader looks for first, above the table.
  const taken = (
    [
      ['first token', timings.ttft],
      ['total', timings.total],
    ] as const
  ).flatMap(([name, ms]) => (ms == null ? [] : [`${name} ${duration(ms).replace(' ', '\u00a0')}`]))
  const summary = [...taken, models.llm].join(' · ')
  const reported = tokens.input != null || tokens.output != null
  const facts = [
    ['Search', trace.retrieval_mode === 'hybrid' ? 'Hybrid (dense and BM25)' : 'Dense only'],
    ['Answered by', models.llm],
    ['Embedder', models.embedder],
    ['Reranker', models.reranker ?? 'No reranker'],
    [
      'Tokens',
      reported ? `${count(tokens.input)} in · ${count(tokens.output)} out` : 'Not reported',
    ],
  ]
  return (
    <div className="text-sm">
      <dl>
        <dt className="text-xs text-muted">Searched for</dt>
        <dd className="mt-0.5 font-semibold whitespace-pre-wrap wrap-anywhere">{trace.query}</dd>
      </dl>
      {/* The model's name keeps its case when no time comes before it. */}
      <p className="mt-3 tabular-nums wrap-anywhere">
        {taken.length > 0 ? summary[0].toUpperCase() + summary.slice(1) : summary}
      </p>
      <Candidates candidates={trace.candidates} citations={citations} />
      <dl
        aria-label="Stage times"
        className="mt-4 grid grid-cols-[repeat(auto-fill,minmax(10rem,1fr))] gap-x-4 text-[0.8125rem] tabular-nums"
      >
        {STAGES.map(([key, name]) => {
          const ms = timings[key]
          return ms == null ? null : (
            <div key={key} className="flex justify-between gap-2 border-b py-1">
              <dt className="text-muted">{name}</dt>
              <dd className="whitespace-nowrap">{duration(ms)}</dd>
            </div>
          )
        })}
      </dl>
      <p className="mt-2 text-xs text-muted">
        First token and total count from when the question arrived. Searches can run side by side,
        so the stages do not add up.
      </p>
      <dl
        aria-label="Models and tokens"
        className="mt-4 grid grid-cols-[auto_minmax(0,1fr)] gap-x-4 gap-y-0.5 text-[0.8125rem]"
      >
        {facts.map(([name, text]) => (
          <div key={name} className="contents">
            <dt className="text-muted">{name}</dt>
            <dd className="wrap-anywhere">{text}</dd>
          </div>
        ))}
      </dl>
    </div>
  )
}

export function TracePanel({ trace, status, citations = [] }: TracePanelProps) {
  if (status === 'loading') {
    return (
      <div role="status" className="space-y-3 py-1">
        <span className="sr-only">Loading the trace</span>
        <Skeleton className="w-3/5" />
        <Skeleton />
        <Skeleton />
        <Skeleton className="w-4/5" />
      </div>
    )
  }
  if (status === 'ready' && trace) return <Ready trace={trace} citations={citations} />
  return (
    <p className="text-sm text-muted">
      {status === 'gone'
        ? 'This trace is no longer available. Traces are kept for 30 days.'
        : 'No trace is stored for this answer. Traces are kept for 30 days.'}
    </p>
  )
}
