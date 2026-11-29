// A public page: no API client, no queries, no Clerk and no request.
import { act, fireEvent, render, screen, within } from '@testing-library/react'
import { MemoryRouter } from 'react-router-dom'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import { finalTurn, recordedRuns } from '@/demo/recording'
import { NOT_FOUND } from '@/features/chat/turn'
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
const REPOSITORY = 'https://github.com/SinisterNycto/DocIntelliPlatform'
const EMAIL = 'swastik.negi2005@gmail.com'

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
const marker = (n: number) => screen.getAllByRole('button', { name: `Source ${n}` })[0]
const evidence = () => screen.getByRole('region', { name: 'Evidence' })
const pageTitle = () => within(evidence()).getByRole('heading', { level: 2 })
const marked = () => [...evidence().querySelectorAll('mark')].map((m) => m.textContent).join('')

function preferReducedMotion() {
  vi.stubGlobal('matchMedia', (query: string) => ({
    matches: query.includes('prefers-reduced-motion'),
    addEventListener: () => {},
    removeEventListener: () => {},
  }))
}

describe('the recorded answer', () => {
  it('shows a short question and answer, without naming a model', () => {
    open()

    expect(screen.getByText(cited.question)).toBeInTheDocument()
    const answer = screen.getByRole('region', { name: 'Recorded answer' })
    expect(answer).toHaveTextContent('does not follow redirects by default')
    expect(document.body).not.toHaveTextContent(cited.model)
    expect(document.body).not.toHaveTextContent(/recorded answer from/i)
    // A first-time visitor reads this: keep a new recording as short.
    expect(finalTurn(cited).content.length).toBeLessThanOrEqual(220)
  })

  it('opens on the first passage, with its closest sentence and no scores', () => {
    open()

    expect(pageTitle()).toHaveTextContent('compatibility.md')
    expect(evidence()).toHaveTextContent('Requests Compatibility Guide › Redirects')
    expect(evidence()).not.toHaveTextContent('raw.githubusercontent.com')
    expect(marked()).toContain('not follow redirects by default')
    expect(evidence()).toHaveTextContent('Closest matching sentence marked')
    expect(document.body).not.toHaveTextContent(/rerank/i)
    expect(marker(1)).toHaveAttribute('aria-pressed', 'true')
  })

  it('shows links inside the passage as plain text, so no one is led away', () => {
    open()

    expect(evidence()).toHaveTextContent('can easily mask unnecessary network')
    expect(within(evidence()).queryByRole('link')).not.toBeInTheDocument()
  })

  it('has a button on the page for each passage', () => {
    open()
    const tab = (n: number) =>
      within(evidence()).getByRole('button', { name: `Read passage ${n}` })
    expect(tab(1)).toHaveAttribute('aria-pressed', 'true')

    fireEvent.click(tab(2))

    expect(pageTitle()).toHaveTextContent('quickstart.md')
    expect(tab(2)).toHaveAttribute('aria-pressed', 'true')
    expect(marker(2)).toHaveAttribute('aria-pressed', 'true')
    // The reader chose: it does not move by itself afterwards.
    fireEvent.click(tab(1))
    advance(60_000)
    expect(pageTitle()).toHaveTextContent('compatibility.md')
  })

  it('shows the passage of the number that is picked, with a sentence marked', () => {
    open()

    fireEvent.click(marker(2))

    expect(pageTitle()).toHaveTextContent('quickstart.md')
    expect(marked()).toContain('follow redirects for all HTTP methods')
    expect(marker(2)).toHaveAttribute('aria-pressed', 'true')
  })

  // On a narrow screen the passage is under the answer: a press must show it.
  it('brings the passage into view when a number is picked, and not by itself', () => {
    const scrolled = vi.fn()
    Element.prototype.scrollIntoView = scrolled
    open()
    advance(4_000)
    expect(scrolled).not.toHaveBeenCalled()

    fireEvent.click(marker(1))

    expect(scrolled).toHaveBeenCalledWith({ block: 'nearest' })
    expect(scrolled.mock.contexts[0]).toBe(evidence())
    delete (Element.prototype as Partial<Element>).scrollIntoView
  })

  it('moves to the second exhibit once by itself, and then stays', () => {
    open()

    advance(4_000)
    expect(pageTitle()).toHaveTextContent('quickstart.md')
    advance(60_000)
    expect(pageTitle()).toHaveTextContent('quickstart.md')
  })

  it('does not move after the reader has picked a number', () => {
    open()

    fireEvent.click(marker(1))
    advance(60_000)

    expect(pageTitle()).toHaveTextContent('compatibility.md')
  })

  it('does not move when motion is reduced', () => {
    preferReducedMotion()
    open()

    advance(60_000)

    expect(pageTitle()).toHaveTextContent('compatibility.md')
  })
})

describe('the thread', () => {
  // jsdom lays nothing out: the passage box shows 100 to 500, and the mark is where we say.
  let markTop = 150
  const rect = (top: number, height: number) =>
    ({ top, bottom: top + height, left: 10, right: 20, width: 10, height }) as DOMRect

  beforeEach(() => {
    markTop = 150
    vi.stubGlobal('matchMedia', (query: string) => ({
      matches: query.includes('min-width'),
      addEventListener: () => {},
      removeEventListener: () => {},
    }))
    vi.spyOn(Element.prototype, 'getBoundingClientRect').mockImplementation(function (
      this: Element,
    ) {
      return this.getAttribute('aria-label') === 'Passage' ? rect(100, 400) : rect(0, 10)
    })
    Element.prototype.getClientRects = () => [rect(markTop, 20)] as unknown as DOMRectList
  })

  afterEach(() => {
    delete (Element.prototype as Partial<Element>).getClientRects
    vi.restoreAllMocks()
  })

  const thread = () => document.querySelector('svg.thread')
  const scrollTo = (top: number) => {
    markTop = top
    fireEvent.scroll(screen.getByRole('group', { name: 'Passage' }))
  }

  it('is drawn only while the marked sentence shows in the passage', () => {
    open()
    expect(thread()).toBeInTheDocument()

    scrollTo(40) // above the box
    expect(thread()).not.toBeInTheDocument()
    scrollTo(600) // below it
    expect(thread()).not.toBeInTheDocument()
    scrollTo(300)
    expect(thread()).toBeInTheDocument()
  })
})

describe('the page', () => {
  beforeEach(open)

  const links = () => screen.getAllByRole('link')
  const hrefs = () => links().map((a) => a.getAttribute('href'))

  it('has one headline', () => {
    expect(screen.getAllByRole('heading', { level: 1 })).toHaveLength(1)
    expect(screen.getByRole('heading', { level: 1 })).toHaveTextContent(
      'Ask your docs. See the source.',
    )
  })

  it('shows a real refused question', () => {
    const section = screen.getByRole('region', { name: /Not in there/ })
    expect(section).toHaveTextContent(refused.question)
    expect(section).toHaveTextContent(NOT_FOUND)
    expect(section).toHaveTextContent('flagged as not cited')
    // The app's own word for a cited passage means nothing to a first-time visitor.
    expect(section).not.toHaveTextContent(/exhibit/i)
  })

  it('links to the source code and to email without printing the address', () => {
    const named = (name: string) => screen.getAllByRole('link', { name })
    for (const link of named('Source code')) expect(link).toHaveAttribute('href', REPOSITORY)
    for (const link of named('Contact')) {
      expect(link).toHaveAttribute('href', `mailto:${EMAIL}`)
    }
    expect(named('Source code')).toHaveLength(2)
    expect(named('Contact')).toHaveLength(2)
    expect(document.body).not.toHaveTextContent(EMAIL)
  })

  it('links to sign-in and to nothing that no longer exists', () => {
    expect(hrefs().filter((href) => href === '/sign-in')).toHaveLength(2)
    expect(hrefs().some((href) => href?.startsWith('/eval'))).toBe(false)
    expect(hrefs().some((href) => href?.startsWith('/app'))).toBe(false)
    expect(document.body).not.toHaveTextContent(/evaluation|\bv1\b|first version/i)
  })

  it('ships the licence of the quoted documentation', () => {
    expect(licence).toContain('Encode OSS Ltd')
    expect(licence).toContain('Redistributions in binary form must reproduce')
  })
})
