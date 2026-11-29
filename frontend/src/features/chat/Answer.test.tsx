import { render, screen, within } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { describe, expect, it, vi } from 'vitest'
import { Answer, type AnswerProps } from './Answer'
import { citation, passage } from './fixtures'
import { NOT_FOUND } from './turn'

// The public landing replay renders Answer: it must not load the client or Clerk.
vi.mock('@clerk/clerk-react', () => {
  throw new Error('Answer must not load Clerk')
})
vi.mock('@/api/client', () => {
  throw new Error('Answer must not load the API client')
})
vi.mock('@/api/queries', () => {
  throw new Error('Answer must not load the queries')
})

function show(props: Partial<AnswerProps> = {}) {
  const all: AnswerProps = {
    question: 'Which responses have no body?',
    state: 'grounded',
    content: 'A 204 response has none.[1]',
    citations: [citation(1)],
    passagesFound: [],
    error: null,
    active: null,
    onOpen: () => {},
    ...props,
  }
  const view = render(<Answer {...all} />)
  const region = view.container.querySelector('[aria-live]') as HTMLElement
  return { ...view, region, all }
}

describe('Answer', () => {
  it('names a found web page by the end of its address, with the whole of it on hover', () => {
    const label = 'https://example.com/docs/compatibility.md'
    show({
      state: 'waiting',
      content: '',
      citations: [],
      passagesFound: [{ n: 1, label, page: null }],
    })
    const found = screen.getByRole('list', { name: 'Passages found' })
    expect(within(found).getByText('compatibility.md')).toHaveAttribute('title', label)
    expect(found).not.toHaveTextContent('https://')
  })

  // The landing page's replay plays by itself: it must not talk over the page.
  it.each(['waiting', 'streaming', 'grounded', 'refused', 'uncited', 'error'] as const)(
    'announces nothing when told not to, while %s',
    (state) => {
      const { container } = show({
        announce: false,
        state,
        content: state === 'waiting' ? '' : 'A 204 response has none.',
        passagesFound: [passage(1)],
        error: { message: 'model down' },
      })
      expect(
        container.querySelector('[aria-live], [aria-busy], [role="status"], [role="alert"]'),
      ).toBeNull()
      expect(container).toHaveTextContent(
        state === 'waiting' ? 'Found 1 passage' : 'A 204 response has none.',
      )
    },
  )

  it('shows the question, the answer and its exhibits', async () => {
    const onOpen = vi.fn()
    show({ onOpen })
    expect(
      screen.getByRole('heading', {
        level: 2,
        name: 'Which responses have no body?',
      }),
    ).toBeInTheDocument()
    await userEvent.click(screen.getByRole('button', { name: 'Exhibit 1' }))
    expect(onOpen).toHaveBeenCalledWith(1)
    expect(screen.getByRole('list', { name: 'Exhibits cited' })).toHaveTextContent('Section 1')
    expect(screen.getByText('Grounded · 1 exhibit')).toBeInTheDocument()
  })

  it.each([
    ['waiting', 'true'],
    ['streaming', 'true'],
    ['grounded', 'false'],
    ['error', 'false'],
  ] as const)('is a polite live region, busy only while running (%s)', (state, busy) => {
    const { region } = show({ state })
    expect(region).toHaveAttribute('aria-live', 'polite')
    expect(region).toHaveAttribute('aria-busy', busy)
  })

  it('keeps the same live region from the first moment to the last', () => {
    const { region, rerender, all, container } = show({
      state: 'waiting',
      content: '',
      citations: [],
    })
    expect(region).toHaveTextContent('Searching your documents')
    rerender(<Answer {...all} />)
    expect(container.querySelector('[aria-live]')).toBe(region)
  })

  it('lists what was found while waiting for the first words', () => {
    const passagesFound = [1, 2, 3, 4, 5].map(passage)
    show({ state: 'waiting', content: '', citations: [], passagesFound })
    expect(screen.getByText('Found 5 passages')).toBeInTheDocument()
    const found = screen.getByRole('list', { name: 'Passages found' })
    expect(
      within(found)
        .getAllByRole('listitem')
        .map((li) => li.textContent),
    ).toEqual(['Section 1', 'Section 2', 'Section 3', 'Section 4', 'Section 5'])
  })

  it('announces what was found from a live region that was there before and is not busy', () => {
    const { rerender, all } = show({ state: 'waiting', content: '', citations: [] })
    const status = screen.getByRole('status')
    expect(status).toBeEmptyDOMElement()
    rerender(<Answer {...all} passagesFound={[passage(1), passage(2)]} />)
    expect(screen.getByRole('status')).toBe(status)
    expect(status).toHaveTextContent('Found 2 passages')
    expect(status.closest('[aria-busy="true"]')).toBeNull()
    rerender(<Answer {...all} state="streaming" content="A 204" passagesFound={[passage(1)]} />)
    expect(status).toBeEmptyDOMElement()
  })

  it('says a refusal has no exhibit', () => {
    show({ state: 'refused', content: NOT_FOUND, citations: [] })
    expect(screen.getByText("No exhibit: the documents don't contain this")).toBeInTheDocument()
    expect(screen.queryByRole('list', { name: 'Exhibits cited' })).not.toBeInTheDocument()
  })

  it('warns when nothing was cited', () => {
    show({ state: 'uncited', content: 'Trust me.', citations: [] })
    expect(screen.getByText('No passage was cited')).toBeInTheDocument()
  })

  it('shows the error with the text kept, and asks again', async () => {
    const onRetry = vi.fn()
    show({
      state: 'error',
      content: 'A 204 resp',
      citations: [],
      error: { message: 'The AI model timed out.' },
      onRetry,
    })
    expect(screen.getByText('A 204 resp')).toBeInTheDocument()
    expect(screen.getByText('The AI model timed out.')).toBeInTheDocument()
    await userEvent.click(screen.getByRole('button', { name: 'Ask again' }))
    expect(onRetry).toHaveBeenCalledOnce()
  })

  it('says an interrupted answer stopped, with no button when it cannot be asked again', () => {
    show({ state: 'incomplete', content: 'A 204', citations: [] })
    expect(screen.getByText('Stopped before finishing')).toBeInTheDocument()
    expect(screen.queryByRole('button', { name: 'Ask again' })).not.toBeInTheDocument()
  })

  it('shows what the page puts in the footer', () => {
    show({ footer: <button type="button">Rate it</button> })
    expect(screen.getByRole('button', { name: 'Rate it' })).toBeInTheDocument()
  })
})
