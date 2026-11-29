import { render, screen, within } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { describe, expect, it, vi } from 'vitest'
import { Answer, type AnswerProps } from './Answer'
import { citation, passage } from './fixtures'
import { NO_DOCUMENTS, NOT_FOUND } from './turn'

// Answer renders from props alone: it must not load the client or Clerk.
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

  it('shows the question, the answer and its sources', async () => {
    const onOpen = vi.fn()
    show({ onOpen })
    expect(
      screen.getByRole('heading', {
        level: 2,
        name: 'Which responses have no body?',
      }),
    ).toBeInTheDocument()
    await userEvent.click(screen.getByRole('button', { name: 'Source 1' }))
    expect(onOpen).toHaveBeenCalledWith(1)
    const sources = screen.getByRole('list', { name: 'Sources cited' })
    expect(sources).toHaveTextContent('Section 1')
    expect(within(sources).getAllByRole('listitem')).toHaveLength(1)
    expect(document.body).not.toHaveTextContent(/grounded|exhibit|not cited|no source cited/i)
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

  it('says plainly that a refused question was not found', () => {
    const { region } = show({ state: 'refused', content: NOT_FOUND, citations: [] })
    expect(region).toHaveTextContent('Not found in your documents')
    expect(region).not.toHaveTextContent(/ingested/)
    expect(screen.queryByRole('list', { name: 'Sources cited' })).not.toBeInTheDocument()
  })

  it('says plainly that there is nothing to read yet', () => {
    const { region } = show({ state: 'no-documents', content: NO_DOCUMENTS, citations: [] })
    expect(region).toHaveTextContent('No documents to read yet')
    expect(region).not.toHaveTextContent(/ingest/i)
  })

  it('notes quietly, under the answer, that no source was cited', () => {
    const { region } = show({ state: 'uncited', content: 'Trust me.', citations: [] })
    expect(region).toHaveTextContent('Trust me.')
    const note = screen.getByText('No source cited. Check this before relying on it.')
    // A line of small muted text, not a warning box with its own role.
    expect(note).toHaveClass('text-muted')
    expect(note.closest('[role="alert"]')).toBeNull()
    expect(note.closest('.border-warn\\/40')).toBeNull()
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
