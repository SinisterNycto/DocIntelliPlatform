// Public page: no API client, queries or Clerk. Every score comes from data/eval.json
// (`npm run eval-data`); the prose around them follows eval/README.md.
import type { ReactNode } from 'react'
import { Link } from 'react-router-dom'
import data from '@/data/eval.json'

const { v1, current, stream } = data
const { retrieval } = current

const score = (value: number) => value.toFixed(3)
const percent = (value: number) => `${(value * 100).toFixed(1)}%`
const seconds = (value: number) => `${value.toFixed(1)} s`
const day = (timestamp: string) => timestamp.slice(0, 10)

type Scores = typeof v1.overall

const MEASURES: { name: string; short?: string; help: string; value: (s: Scores) => string }[] = [
  {
    name: 'Recall@5',
    help: 'Share of the needed quotes found in the top 5 search results',
    value: (s) => score(s['recall@5']),
  },
  {
    name: 'MRR',
    help: 'How high the first useful search result ranks; 1 means always first',
    value: (s) => score(s.mrr),
  },
  {
    name: 'Correctness',
    help: 'Judged against a reference answer; a partial answer counts half',
    value: (s) => score(s.correctness),
  },
  {
    name: 'Faithfulness',
    help: 'Share of claims supported by the passages the model was given',
    value: (s) => score(s.faithfulness),
  },
  {
    name: 'Refusal accuracy',
    help: 'Share of unanswerable questions that were declined',
    value: (s) => score(s.refusal_accuracy),
  },
  {
    name: 'False refusals',
    help: 'Share of answerable questions that were declined; lower is better',
    value: (s) => percent(s.false_refusal_rate),
  },
  {
    name: 'Questions with no answer',
    short: 'No answer',
    help: 'Errors, left out of every other score',
    value: (s) => String(s.errors),
  },
]

const CORPORA = [
  ['handbook', 'Company handbook (fictional)'],
  ['httpx', 'httpx documentation'],
  ['rfc9110', 'RFC 9110 (HTTP semantics)'],
] as const

const RUNS = [
  ['v1', v1],
  ['v2', current],
] as const

const head = 'py-2 pl-3 font-semibold'
const cell = 'py-2 pl-3 text-right whitespace-nowrap'

/** A table wider than a phone scrolls inside this box, by touch or keyboard. */
function ScrollTable({
  label,
  className = '',
  children,
}: {
  label: string
  className?: string
  children: ReactNode
}) {
  return (
    <div role="region" aria-label={label} tabIndex={0} className="mt-3 overflow-x-auto">
      <table className={`w-full border-t-2 border-ink text-sm ${className}`}>
        <caption className="sr-only">{label}</caption>
        {children}
      </table>
    </div>
  )
}

function Section({ title, children }: { title: string; children: ReactNode }) {
  return (
    <section className="mt-12">
      <h2 className="text-lg font-semibold">{title}</h2>
      {children}
    </section>
  )
}

export default function Eval() {
  return (
    <div className="min-h-dvh">
      <header className="flex min-h-14 items-center border-b px-4 py-2 sm:px-8">
        <Link to="/" className="text-lg font-bold text-ink no-underline">
          DocIntelli
        </Link>
      </header>
      <main className="mx-auto max-w-3xl px-4 py-8 sm:px-8">
        <h1 className="text-2xl font-semibold">Evaluation</h1>
        <p className="mt-3 max-w-[70ch]">
          v1 is the first version of DocIntelli and v2 is the rebuild. Both were asked the same{' '}
          {v1.items} questions about three sets of documents, with the same model writing and judging
          the answers, so the two columns compare directly.
        </p>

        <Section title="v1 and v2">
          <ScrollTable label="v1 and v2 over all questions">
            <thead className="text-muted">
              <tr className="border-b">
                <th scope="col" className="py-2 text-left font-semibold">
                  Measure
                </th>
                {RUNS.map(([name]) => (
                  <th key={name} scope="col" className={`${head} text-right`}>
                    {name}
                  </th>
                ))}
              </tr>
            </thead>
            <tbody>
              {MEASURES.map((measure) => (
                <tr key={measure.name} className="border-b align-top">
                  <th scope="row" className="py-2 text-left font-semibold">
                    {measure.name}
                    <span className="block font-normal text-muted">{measure.help}</span>
                  </th>
                  {RUNS.map(([name, run]) => (
                    <td key={name} className={`${cell} text-base`}>
                      {measure.value(run.overall)}
                    </td>
                  ))}
                </tr>
              ))}
            </tbody>
          </ScrollTable>
          <p className="mt-2 text-sm text-muted">
            v1 is the run <code>{v1.label}</code> of {day(v1.started_at)}; v2 is the run{' '}
            <code>{current.label}</code> of {day(current.started_at)}.
          </p>
        </Section>

        <Section title="Limits of these numbers">
          <ul className="mt-3 max-w-[70ch] list-disc space-y-2 pl-5">
            <li>
              In both v1 and v2 the judge is the model that wrote the answers (
              {current.judge_model}), so it may favour its own writing. Its labels were not checked
              by hand.
            </li>
            <li>
              {current.overall.errors} of {current.items} questions got no answer in the v2 run, all
              of them follow-up questions: the hosted model kept returning “503, high demand”. They
              are counted as errors and left out of the quality scores. v1 had {v1.overall.errors}.
            </li>
            <li>
              That also removes them from v2’s recall@5 and MRR. A later run of search alone, with
              no answers written or judged ({day(retrieval.started_at)}), covered all{' '}
              {retrieval.items} answerable questions: recall@5{' '}
              {score(retrieval.overall['recall@5'])}, MRR {score(retrieval.overall.mrr)}.
            </li>
            <li>
              Recall@5 and MRR search with a labelled, standalone form of each follow-up question,
              so they leave out the app’s own rewriting of follow-ups.
            </li>
            <li>
              The v2 and streaming runs were made before later code review fixes and were not
              re-run.
            </li>
            <li>
              The v1 and v2 answers come from {current.generator_model}, a hosted model, while the
              app’s local default is {stream.generator_model}, which was less accurate in the same
              suite.
            </li>
            <li>
              v2’s settings were chosen on the same questions it is scored on. There is no held-out
              set, so expect these numbers to be optimistic.
            </li>
            <li>
              Each column is a single run. With {v1.items} questions and a model as judge, a
              difference of a few points can be noise.
            </li>
          </ul>
        </Section>

        <Section title="By set of documents">
          <p className="mt-2 max-w-[70ch]">
            Each set has {v1.corpora.handbook.n} questions, so a single question moves a score by
            several points.
          </p>
          <ScrollTable label="Scores by corpus" className="min-w-[44rem]">
            <thead className="align-bottom text-muted">
              <tr className="border-b">
                <th scope="col" className="py-2 text-left font-semibold">
                  Documents
                </th>
                <th scope="col" className={`${head} text-left`}>
                  Version
                </th>
                {MEASURES.map((measure) => (
                  <th key={measure.name} scope="col" className={`${head} text-right`}>
                    {measure.short ?? measure.name}
                  </th>
                ))}
              </tr>
            </thead>
            {CORPORA.map(([key, title]) => (
              <tbody key={key} className="border-b">
                {RUNS.map(([name, run], index) => (
                  <tr key={name} className="align-top">
                    {index === 0 && (
                      <th
                        scope="rowgroup"
                        rowSpan={RUNS.length}
                        className="w-36 py-2 text-left font-semibold"
                      >
                        {title}
                      </th>
                    )}
                    <th scope="row" className={`${head} text-left`}>
                      {name}
                    </th>
                    {MEASURES.map((measure) => (
                      <td key={measure.name} className={cell}>
                        {measure.value(run.corpora[key])}
                      </td>
                    ))}
                  </tr>
                ))}
              </tbody>
            ))}
          </ScrollTable>
        </Section>

        <Section title="Streaming on the local model">
          <div className="mt-2 max-w-[70ch] space-y-3">
            <p>
              A separate run of {stream.items} questions from the company handbook only, sent through
              the app’s own streaming API, written by {stream.generator_model} and judged by{' '}
              {stream.judge_model}. Errors: {stream.overall.errors}.
            </p>
            <p>
              A judge other than the writer limits self-preference bias but does not remove it. This
              run’s labels were not checked by hand either.
            </p>
            <p className="font-semibold">
              The first-token target was missed: 95th percentile{' '}
              {seconds(stream.overall.ttft_p95)}, target under 6 s.
            </p>
            <p>
              The target is for a local 8B model on an M-series Mac. This run’s Mac was on battery
              with Low Power Mode on, which probably slowed it. The run was not repeated on mains
              power, so whether the target is met there is unknown.
            </p>
          </div>
          <ScrollTable label="Streaming response times">
            <thead className="text-muted">
              <tr className="border-b">
                <th scope="col" className="py-2 text-left font-semibold">
                  Time from asking to
                </th>
                <th scope="col" className={`${head} text-right`}>
                  Median
                </th>
                <th scope="col" className={`${head} text-right`}>
                  95th percentile
                </th>
              </tr>
            </thead>
            <tbody>
              <tr className="border-b">
                <th scope="row" className="py-2 text-left font-semibold">
                  First token
                </th>
                <td className={cell}>{seconds(stream.overall.ttft_p50)}</td>
                <td className={cell}>{seconds(stream.overall.ttft_p95)}</td>
              </tr>
              <tr className="border-b">
                <th scope="row" className="py-2 text-left font-semibold">
                  Whole answer
                </th>
                <td className={cell}>{seconds(stream.overall.chat_p50)}</td>
                <td className={cell}>{seconds(stream.overall.chat_p95)}</td>
              </tr>
            </tbody>
          </ScrollTable>
          <p className="mt-3 max-w-[70ch]">
            Quality in the same run: correctness {score(stream.overall.correctness)}, faithfulness{' '}
            {score(stream.overall.faithfulness)}, refusal accuracy{' '}
            {score(stream.overall.refusal_accuracy)}, false refusals{' '}
            {percent(stream.overall.false_refusal_rate)}.
          </p>
        </Section>

        <footer className="mt-12 border-t pt-4 text-sm text-muted">
          <p className="max-w-[70ch]">
            A script copies the scores from <code>eval/results/</code> in the repository, and CI
            fails if this page’s copy is out of date. <code>eval/README.md</code> explains each
            measure and run.
          </p>
        </footer>
      </main>
    </div>
  )
}
