// How one answer was found, from props alone: no API, no Clerk. The public replay on the
// landing page renders it too.
import type { Schema } from '@/api/client'
import { Skeleton } from '@/ui/Skeleton'

type Trace = Schema['TraceOut']
type Candidate = Schema['TraceCandidateOut']

export type TracePanelProps = {
  trace: Trace | null
  /** `gone`: the API no longer has it. `none`: the answer never had one to ask for. */
  status: 'ready' | 'loading' | 'gone' | 'none'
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

// A web page's label is its address; the scheme only takes room in a narrow column.
const short = (label: string) => label.replace(/^https?:\/\/(www\.)?/i, '')

const COLUMNS: [string, (c: Candidate) => string][] = [
  ['Dense', (c) => value(c.dense_rank)],
  ['BM25', (c) => value(c.lexical_rank)],
  ['Fused', (c) => value(c.fused_score, 3)],
  ['Rerank', (c) => value(c.rerank_score, 2)],
  ['Final', (c) => value(c.final_rank)],
]

function Candidates({ candidates }: { candidates: Candidate[] }) {
  if (candidates.length === 0) {
    return <p className="mt-3">No passage was found for this question.</p>
  }
  return (
    <>
      {/* Wider than a narrow column: it scrolls in its own box, also by keyboard. */}
      <div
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
            {candidates.map((candidate) => {
              const used = candidate.final_rank != null
              return (
                <tr key={candidate.chunk_id} className="border-b align-top">
                  <th scope="row" className="py-1.5 pr-2 text-left font-normal">
                    <div className="min-w-24 wrap-anywhere">
                      <span
                        title={candidate.label ?? undefined}
                        className={used ? 'font-semibold' : 'text-muted'}
                      >
                        {candidate.label ? short(candidate.label) : 'Removed document'}
                      </span>
                      {used && (
                        <span className="ml-1.5 inline-block rounded-sm bg-mark px-1 text-xs">
                          used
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
      <p className="mt-2 text-xs text-muted">
        Used passages were given to the model. Dense, BM25 and Final are positions (1 is best);
        Fused and Rerank are scores.
      </p>
    </>
  )
}

function Ready({ trace }: { trace: Trace }) {
  const { models, tokens, timings } = trace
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
      <Candidates candidates={trace.candidates} />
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

export function TracePanel({ trace, status }: TracePanelProps) {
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
  if (status === 'ready' && trace) return <Ready trace={trace} />
  return (
    <p className="text-sm text-muted">
      {status === 'gone'
        ? 'This trace is no longer available. Traces are kept for 30 days.'
        : 'No trace is stored for this answer. Traces are kept for 30 days.'}
    </p>
  )
}
