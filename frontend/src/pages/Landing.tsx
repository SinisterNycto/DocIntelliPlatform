// The public landing page: the headline, the replay and the eval results. No API client,
// queries or Clerk, and no request. Every score comes from data/eval.json.
import { Link } from 'react-router-dom'
import data from '@/data/eval.json'
import { MEASURES } from '@/data/measures'
import { Replay } from '@/demo/Replay'
import { useTitle } from '@/ui/useTitle'

const REPOSITORY = 'https://github.com/SinisterNycto/DocIntelliPlatform'

const { v1, current, stream } = data

const POINTS = [
  [
    'Self-hosted, your text stays home',
    'When you run DocIntelli yourself, document text and titles stay in your own MongoDB, and the model runs locally unless you configure a hosted one. Pinecone gets only vectors and opaque ids, though vectors can partly be turned back into text. A hosted demo is different: it uses a hosted database and model for public sample documents, so don’t upload private documents to one.',
  ],
  [
    'Cited or refused',
    'An answer points to numbered passages, or says the documents don’t contain it. If the model does neither, the answer is marked as not cited. A citation names a whole passage: the highlighted sentence is only the closest match, picked in your browser.',
  ],
  [
    'Measured',
    `A committed eval suite asks each version the same ${v1.items} questions and judges the answers, with the first version as the baseline.`,
  ],
]

const link = 'inline-flex min-h-10 items-center text-blue underline pointer-coarse:min-h-11'

export default function Landing() {
  useTitle('Cited or refused answers')
  return (
    <div className="min-h-dvh">
      <header className="flex min-h-14 flex-wrap items-center justify-between gap-x-6 border-b px-4 py-1 sm:px-8">
        <span className="text-lg font-bold">DocIntelli</span>
        <nav
          aria-label="Main"
          className="flex flex-wrap items-center gap-x-5 text-sm font-semibold"
        >
          <Link to="/eval" className={link}>
            Evaluation
          </Link>
          <a href={REPOSITORY} className={link}>
            GitHub
          </a>
          <Link to="/sign-in" className={link}>
            Sign in
          </Link>
        </nav>
      </header>

      <main className="mx-auto max-w-[82rem] px-4 pb-16 sm:px-8">
        <div className="py-5 sm:py-6">
          <h1 className="text-3xl leading-tight font-bold tracking-tight sm:text-4xl">
            Answers from your documents, cited or refused
          </h1>
          <p className="mt-3 max-w-[62ch] text-base">
            DocIntelli answers from the web pages, repositories and files you add and shows the
            passages it used, or says they don’t contain the answer. An answer that does neither is
            marked “Not cited”. Open a number to read its passage.
          </p>
        </div>

        <Replay />

        <div className="max-w-3xl">
          <section aria-labelledby="behaves" className="mt-16">
            <h2 id="behaves" className="text-xl font-semibold">
              How it behaves
            </h2>
            <dl className="mt-4 border-t-2 border-ink">
              {POINTS.map(([term, text]) => (
                <div
                  key={term}
                  className="grid gap-x-6 gap-y-1 border-b py-4 sm:grid-cols-[12rem_1fr]"
                >
                  <dt className="font-semibold">{term}</dt>
                  <dd>{text}</dd>
                </div>
              ))}
            </dl>
          </section>

          <section aria-labelledby="measured" className="mt-16">
            <h2 id="measured" className="text-xl font-semibold">
              Measured against v1
            </h2>
            <table className="mt-4 w-full border-t-2 border-ink text-sm">
              <caption className="sr-only">v1 and v2 over all questions</caption>
              <thead className="text-muted">
                <tr className="border-b">
                  <th scope="col" className="py-2 text-left font-semibold">
                    Measure
                  </th>
                  <th scope="col" className="py-2 pl-3 text-right font-semibold">
                    v1
                  </th>
                  <th scope="col" className="py-2 pl-3 text-right font-semibold">
                    v2
                  </th>
                </tr>
              </thead>
              <tbody>
                {MEASURES.map((measure) => (
                  <tr key={measure.name} className="border-b align-top">
                    <th scope="row" className="py-2 text-left font-semibold">
                      {measure.name}
                      <span className="block font-normal text-muted">{measure.help}</span>
                    </th>
                    {[v1, current].map((run) => (
                      <td
                        key={run.label}
                        className="py-2 pl-3 text-right text-base whitespace-nowrap"
                      >
                        {measure.value(run.overall)}
                      </td>
                    ))}
                  </tr>
                ))}
              </tbody>
            </table>
            <h3 className="mt-6 font-semibold">Read them with these limits</h3>
            <ul className="mt-2 list-disc space-y-1.5 pl-5">
              <li>
                The judge is the model that wrote the answers ({current.judge_model}), so it may
                favour its own writing, and its labels were not checked by hand.
              </li>
              <li>
                {current.overall.errors} of {current.items} questions got no answer in the v2 run
                and are left out of its quality scores.
              </li>
              <li>
                These answers come from {current.generator_model}, a hosted model. The replay above
                and the local default use {stream.generator_model}, which was less accurate in the
                same suite.
              </li>
              <li>
                v2’s settings were chosen on the same questions it is scored on, and each column is
                a single run.
              </li>
            </ul>
            <p className="mt-4">
              <Link to="/eval" className="text-blue underline">
                Full results and how they were measured
              </Link>
            </p>
          </section>
        </div>
      </main>
    </div>
  )
}
