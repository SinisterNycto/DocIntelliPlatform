// The public landing page: a recorded answer and its source, and a recorded refusal. No API
// client, queries or Clerk, and no request.
import { Link } from 'react-router-dom'
import { finalTurn, recordedRuns } from '@/demo/recording'
import { Thread } from '@/demo/Thread'
import { useTitle } from '@/ui/useTitle'

const REPOSITORY = 'https://github.com/SinisterNycto/DocIntelliPlatform'
const CONTACT = 'mailto:swastik.negi2005@gmail.com'

const refused = recordedRuns[1]
const refusal = finalTurn(refused).content

const target = 'inline-flex min-h-10 items-center pointer-coarse:min-h-11'

function OutLinks({ className }: { className: string }) {
  return (
    <>
      <a href={REPOSITORY} className={className}>
        Source code
      </a>
      <a href={CONTACT} className={className}>
        Contact
      </a>
    </>
  )
}

export default function Landing() {
  useTitle('Ask your docs, see the source')
  return (
    <div className="min-h-dvh">
      <div className="on-blue overflow-hidden bg-blue text-white">
        <header className="flex flex-wrap items-center justify-between gap-x-6 px-5 py-3 lg:px-14">
          <span className="text-xl font-extrabold tracking-tight">DocIntelli</span>
          <nav aria-label="Main" className="flex flex-wrap items-center gap-x-6 font-semibold">
            <OutLinks className={target} />
            <Link to="/sign-in" className={target}>
              Sign in
            </Link>
          </nav>
        </header>

        <main className="mx-auto max-w-[90rem] px-5 pt-6 pb-12 lg:px-14">
          <Thread
            after={
              <div className="mt-8 flex flex-wrap items-center gap-x-6 gap-y-3">
                <Link
                  to="/sign-in"
                  className="inline-flex min-h-11 items-center rounded-[10px] bg-white px-6 font-extrabold text-blue"
                >
                  Sign in to use your docs
                </Link>
                <p className="text-white/85">
                  It answers with its pages, or says they don’t have it.
                </p>
              </div>
            }
          >
            <h1 className="text-[clamp(2.25rem,4vw,3.75rem)] leading-[1.02] font-extrabold tracking-[-0.04em]">
              Ask your docs.
              <br /> See the source.
            </h1>
          </Thread>
        </main>
      </div>

      <section
        aria-labelledby="refusal"
        className="mx-auto grid max-w-[73rem] items-center gap-10 px-5 py-20 md:grid-cols-2 md:gap-16 lg:py-24"
      >
        <div>
          <h2
            id="refusal"
            className="text-[clamp(1.75rem,3vw,2.5rem)] leading-[1.08] font-extrabold tracking-[-0.035em]"
          >
            Not in there?
            <br /> It says so.
          </h2>
          <p className="mt-4 max-w-[46ch] text-base text-muted">
            An answer cites its passages or refuses. If the model does neither, it is flagged as not
            cited.
          </p>
        </div>
        <div className="rounded-2xl border-2 border-dashed border-muted/40 p-6">
          <p className="text-lg font-extrabold">{refused.question}</p>
          <p className="mt-3 text-muted">{refusal}</p>
        </div>
      </section>

      <footer className="flex flex-wrap items-center justify-between gap-6 bg-ink px-5 py-10 text-white lg:px-14">
        <div>
          <p className="text-xl font-extrabold tracking-tight">DocIntelli</p>
          <p className="mt-1 text-white/70">Built by Swastik Negi.</p>
        </div>
        <nav aria-label="Elsewhere" className="on-blue flex flex-wrap gap-x-10 font-bold">
          <OutLinks
            className={`${target} underline decoration-highlight decoration-2 underline-offset-[6px]`}
          />
        </nav>
      </footer>
    </div>
  )
}
