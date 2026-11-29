// A public page: no API client, no queries, no Clerk and no request.
import { act, fireEvent, render, screen, within } from '@testing-library/react'
import { MemoryRouter } from 'react-router-dom'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import data from '@/data/eval.json'
import { firstTokenMs, recordedRuns } from '@/demo/playback'
import { screenWidth } from '@/test/screen'
import licence from '../../public/licenses/httpx.txt?raw'
import Landing from './Landing'

vi.mock('@clerk/clerk-react', () => {
  throw new Error('the landing page must not load Clerk')
})
vi.mock('@/api/client', () => {
  throw new Error('the landing page must not load the API client')
})
vi.mock('@/api/queries', () => {
  throw new Error('the landing page must not load the queries')
})

const [cited, refused] = recordedRuns
const GROUNDED = 'Grounded · 2 exhibits'
const REFUSED = "No exhibit: the documents don't contain this"

const fetch = vi.fn()

beforeEach(() => {
  vi.useFakeTimers()
  vi.stubGlobal('fetch', fetch)
  fetch.mockClear()
})

// Every test ends without a request having been made.
afterEach(() => {
  vi.useRealTimers()
  expect(fetch).not.toHaveBeenCalled()
})

function open() {
  return render(
    <MemoryRouter>
      <Landing />
    </MemoryRouter>,
  )
}

const advance = (ms: number) => act(() => vi.advanceTimersByTime(ms))
const press = (name: string | RegExp) => fireEvent.click(screen.getByRole('button', { name }))
const replay = () => screen.getByRole('region', { name: 'Recorded answers' })
const skip = () => press('Skip')
// The first button of that name is the marker in the answer.
const marker = (n: number) => screen.getAllByRole('button', { name: `Exhibit ${n}` })[0]
const evidence = () => screen.getByRole('region', { name: 'Evidence' })

function preferReducedMotion() {
  vi.stubGlobal('matchMedia', (query: string) => ({
    matches: query.includes('prefers-reduced-motion') || query.includes('min-width'),
    addEventListener: () => {},
    removeEventListener: () => {},
  }))
}

describe('the replay', () => {
  it('says it is a recorded answer, by which model, when, and how long the first token took', () => {
    open()

    const label = within(replay()).getByText(/^Recorded answer/)
    expect(label).toHaveTextContent(cited.model)
    expect(label).toHaveTextContent(cited.recorded_at.slice(0, 10))
    const seconds = (firstTokenMs(cited) / 1000).toFixed(1)
    expect(label).toHaveTextContent(`first token after ${seconds} s`)
    expect(replay()).toHaveTextContent('Pauses are cut to 0.6 s')
  })

  it('plays the events in order, waiting no longer than 0.6 s for any of them', () => {
    open()
    expect(screen.getByRole('heading', { name: cited.question })).toBeInTheDocument()
    expect(screen.queryByText(/^Found/)).not.toBeInTheDocument()

    advance(600)
    expect(screen.getByText('Found 5 passages')).toBeInTheDocument()
    expect(replay()).toHaveTextContent('Exhibits appear when the answer is finished.')
    expect(replay()).toHaveTextContent('The trace appears when the answer is finished.')

    // The first token took seconds; the rest follow at the pace they came.
    advance(600)
    advance(500)
    expect(replay()).toHaveTextContent('states that')
    expect(screen.queryByText(GROUNDED)).not.toBeInTheDocument()

    advance(10_000)
    expect(screen.getByText(GROUNDED)).toBeInTheDocument()
    expect(screen.getByRole('button', { name: 'Play again' })).toBeInTheDocument()
  })

  it('jumps to the end with "Skip", and can be played again', () => {
    open()

    skip()
    expect(screen.getByText(GROUNDED)).toBeInTheDocument()

    press('Play again')
    expect(screen.queryByText(GROUNDED)).not.toBeInTheDocument()
    advance(10_000)
    expect(screen.getByText(GROUNDED)).toBeInTheDocument()
  })

  it('shows the finished answer at once when motion is reduced', () => {
    preferReducedMotion()
    open()

    expect(screen.getByText(GROUNDED)).toBeInTheDocument()
    expect(screen.queryByRole('button', { name: 'Skip' })).not.toBeInTheDocument()
    expect(screen.queryByRole('button', { name: 'Play again' })).not.toBeInTheDocument()
  })

  it('announces nothing, playing by itself or by request', () => {
    open()
    const live = () => replay().querySelector('[aria-live], [role="status"], [role="alert"]')

    for (const wait of [600, 600, 500, 10_000]) {
      advance(wait)
      expect(live()).toBeNull()
    }
    press('A refusal')
    advance(600)
    expect(live()).toBeNull()
  })

  it('names the pages by the end of their address', () => {
    open()
    skip()

    expect(replay()).toHaveTextContent('quickstart.md')
    expect(replay()).not.toHaveTextContent('raw.githubusercontent.com')
  })

  it('opens the exhibit of a clicked marker, with its closest sentence marked', () => {
    open()
    skip()
    expect(within(evidence()).getByRole('tab', { name: 'Exhibit 1' })).toHaveAttribute(
      'aria-selected',
      'true',
    )

    fireEvent.click(marker(2))

    expect(within(evidence()).getByRole('tab', { name: 'Exhibit 2' })).toHaveAttribute(
      'aria-selected',
      'true',
    )
    expect(within(evidence()).getByRole('heading', { name: /^Exhibit 2 · / })).toBeInTheDocument()
    expect(evidence()).toHaveTextContent('Requests Compatibility Guide › Redirects')
    expect(evidence().querySelector('mark')).toHaveTextContent(
      'You can still enable behaviour to automatically follow redirects',
    )
    expect(evidence()).toHaveTextContent('Marked: closest matching sentence')
    expect(marker(2)).toHaveAttribute('aria-pressed', 'true')
  })

  it('shows how the answer was found beside the sheet on a wide screen', () => {
    open()
    skip()

    expect(screen.getByRole('heading', { name: 'How this answer was found' })).toBeInTheDocument()
    expect(screen.getByRole('region', { name: 'Candidate passages' })).toBeInTheDocument()
    expect(replay()).toHaveTextContent(cited.trace.models.llm)
  })

  it('scrolls a long passage inside the sheet, so the trace stays close under it', () => {
    open()
    skip()

    expect(within(evidence()).getByRole('tabpanel')).toHaveClass('overflow-y-auto')
  })

  it('names the exhibits in the trace, and their section in the list', () => {
    open()
    skip()

    const table = screen.getByRole('region', { name: 'Candidate passages' })
    expect(within(table).getByText('Exhibit 1')).toBeInTheDocument()
    expect(within(table).getByText('Exhibit 2')).toBeInTheDocument()
    expect(screen.getByRole('list', { name: 'Exhibits cited' })).toHaveTextContent(
      'QuickStart › Redirection and History',
    )
  })

  it('shows the used rows of the other run afresh when it is chosen', () => {
    open()
    skip()
    press(/^Show all/)

    press('A refusal')
    advance(10_000)

    expect(screen.getByRole('button', { name: /^Show all/ })).toHaveAttribute(
      'aria-expanded',
      'false',
    )
  })

  it('keeps the trace behind "How this was found" below that width', () => {
    screenWidth(1100)
    open()
    skip()
    expect(screen.queryByRole('region', { name: 'Candidate passages' })).not.toBeInTheDocument()

    press('How this was found')

    expect(screen.getByRole('region', { name: 'Candidate passages' })).toBeInTheDocument()
    expect(screen.getByRole('button', { name: 'How this was found' })).toHaveAttribute(
      'aria-expanded',
      'true',
    )
  })

  // Where the sheet is under the answer, or reaches past the screen, a press must show it.
  it('brings the sheet into view when an exhibit is opened, and not by itself', () => {
    const scrolled = vi.fn()
    Element.prototype.scrollIntoView = scrolled
    screenWidth(800)
    open()
    skip()
    expect(scrolled).not.toHaveBeenCalled()

    fireEvent.click(marker(2))

    expect(scrolled).toHaveBeenCalledWith({ block: 'nearest' })
    expect(scrolled.mock.contexts[0]).toContainElement(evidence())
    delete (Element.prototype as Partial<Element>).scrollIntoView
  })

  it('opens the exhibit in a bottom sheet on a phone', () => {
    screenWidth(390)
    open()
    skip()
    expect(screen.queryByRole('region', { name: 'Evidence' })).not.toBeInTheDocument()

    fireEvent.click(marker(2))

    const sheet = screen.getByRole('dialog', { name: 'Exhibit' })
    expect(within(sheet).getByRole('tab', { name: 'Exhibit 2' })).toHaveAttribute(
      'aria-selected',
      'true',
    )
    fireEvent.click(within(sheet).getByRole('button', { name: 'Close' }))
    expect(screen.queryByRole('dialog', { name: 'Exhibit' })).not.toBeInTheDocument()
  })

  it('plays the refusal when it is chosen', () => {
    open()
    skip()

    press('A refusal')

    expect(screen.getByRole('button', { name: 'A refusal' })).toHaveAttribute(
      'aria-pressed',
      'true',
    )
    expect(screen.getByRole('heading', { name: refused.question })).toBeInTheDocument()
    expect(screen.queryByText(REFUSED)).not.toBeInTheDocument()
    advance(10_000)
    expect(screen.getByText(REFUSED)).toBeInTheDocument()
    expect(evidence()).toHaveTextContent('This answer has no exhibit.')
    expect(screen.getByRole('region', { name: 'Candidate passages' })).toBeInTheDocument()
  })

  it('credits the HTTPX documentation and ships its licence', () => {
    open()

    expect(replay()).toHaveTextContent('HTTPX documentation, © Encode OSS Ltd')
    expect(screen.getByRole('link', { name: 'BSD-3-Clause licence' })).toHaveAttribute(
      'href',
      '/licenses/httpx.txt',
    )
    expect(licence).toContain('Encode OSS Ltd')
    expect(licence).toContain('Redistributions in binary form must reproduce')
  })
})

describe('the page', () => {
  beforeEach(open)

  const links = () => screen.getAllByRole('link').map((a) => a.getAttribute('href'))

  it('has one headline and three points', () => {
    expect(screen.getAllByRole('heading', { level: 1 })).toHaveLength(1)
    expect(screen.getByRole('heading', { level: 1, name: /cited or refused/i })).toBeInTheDocument()
    const points = screen.getByRole('region', { name: 'How it behaves' })
    expect(
      within(points)
        .getAllByRole('term')
        .map((term) => term.textContent),
    ).toEqual(['Self-hosted, your text stays home', 'Cited or refused', 'Measured'])
  })

  it('claims privacy only for running it yourself, and warns about a hosted demo', () => {
    const points = screen.getByRole('region', { name: 'How it behaves' })
    const [privacy] = within(points).getAllByRole('definition')
    expect(privacy).toHaveTextContent('When you run DocIntelli yourself')
    expect(privacy).toHaveTextContent('A hosted demo is different')
    expect(privacy).toHaveTextContent('don’t upload private documents')
    expect(privacy).toHaveTextContent('vectors can partly be turned back into text')
  })

  it('names the third outcome beside the headline', () => {
    const intro = screen.getByRole('heading', { level: 1 }).parentElement!
    expect(intro).toHaveTextContent('says they don’t contain the answer')
    expect(intro).toHaveTextContent('does neither is marked “Not cited”')
  })

  it('links to the evaluation, to GitHub, and to sign-in exactly once', () => {
    expect(links()).toContain('/eval')
    expect(links()).toContain('https://github.com/SinisterNycto/DocIntelliPlatform')
    expect(links().filter((href) => href?.startsWith('/sign-in'))).toEqual(['/sign-in'])
    expect(links().filter((href) => href?.startsWith('/app'))).toEqual([])
  })

  it('quotes the eval results from data/eval.json', () => {
    const table = screen.getByRole('table', { name: 'v1 and v2 over all questions' })
    const row = (name: string) =>
      within(within(table).getByRole('row', { name: new RegExp(`^${name}`) }))
        .getAllByRole('cell')
        .map((cell) => cell.textContent)
    const { v1, current } = data
    expect(row('Recall@5')).toEqual([
      v1.overall['recall@5'].toFixed(3),
      current.overall['recall@5'].toFixed(3),
    ])
    expect(row('Correctness')).toEqual([
      v1.overall.correctness.toFixed(3),
      current.overall.correctness.toFixed(3),
    ])
    expect(row('False refusals')).toEqual(['14.7%', '1.4%'])
  })

  it('states the limits beside the numbers', () => {
    const { current, stream } = data
    const section = screen.getByRole('region', { name: 'Measured against v1' })
    expect(section).toHaveTextContent('judge is the model that wrote the answers')
    expect(section).toHaveTextContent('not checked by hand')
    expect(section).toHaveTextContent(
      `${current.overall.errors} of ${current.items} questions got no answer`,
    )
    expect(section).toHaveTextContent(current.generator_model)
    expect(section).toHaveTextContent(stream.generator_model)
    expect(section).toHaveTextContent('chosen on the same questions')
  })
})
