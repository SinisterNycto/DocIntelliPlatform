import { render, screen, within } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { describe, expect, it } from 'vitest'
import { citation, trace } from '@/features/chat/fixtures'
import { TracePanel } from './TracePanel'

const cells = (row: HTMLElement) =>
  within(row)
    .getAllByRole('cell')
    .map((cell) => cell.textContent)

const rows = () => within(screen.getByRole('table')).getAllByRole('row').slice(1)

const showAll = () => userEvent.click(screen.getByRole('button', { name: /^Show all/ }))

describe('TracePanel', () => {
  it('shows the standalone question that was searched for', () => {
    render(<TracePanel trace={trace()} status="ready" />)
    expect(screen.getByText('Searched for')).toBeInTheDocument()
    expect(screen.getByText('Which status codes forbid a body?')).toBeInTheDocument()
  })

  it('has one row per candidate with its ranks and scores', async () => {
    render(<TracePanel trace={trace()} status="ready" />)
    await showAll()
    const headers = screen.getAllByRole('columnheader').map((h) => h.textContent)
    expect(headers).toEqual(['Passage', 'Dense', 'BM25', 'Fused', 'Rerank', 'Final'])
    expect(rows()).toHaveLength(3)
    expect(within(rows()[0]).getByRole('rowheader')).toHaveTextContent('Section 1')
    expect(cells(rows()[0])).toEqual(['1', '2', '0.033', '8.41', '1'])
  })

  it('marks the candidates that were used', async () => {
    render(<TracePanel trace={trace()} status="ready" />)
    await showAll()
    const used = rows().map((row) => within(row).queryByText('used') !== null)
    expect(used).toEqual([true, true, false])
  })

  it('writes a missing rank or score as a dash', async () => {
    render(<TracePanel trace={trace()} status="ready" />)
    await showAll()
    expect(cells(rows()[1])).toEqual(['2', '–', '0.033', '-3.20', '2'])
    expect(cells(rows()[2])).toEqual(['–', '4', '–', '–', '–'])
  })

  it('shows the used passages first, with the rest behind a button', async () => {
    const [first, second, third] = trace().candidates
    render(<TracePanel trace={trace({ candidates: [third, second, first] })} status="ready" />)
    const names = () => rows().map((row) => within(row).getByRole('rowheader').textContent)
    expect(names()).toEqual(['Section 1used', 'Section 2used'])
    const button = screen.getByRole('button', { name: 'Show all 3 candidates' })
    expect(button).toHaveAttribute('aria-expanded', 'false')

    await userEvent.click(button)
    expect(names()).toEqual(['Section 1used', 'Section 2used', 'Section 3'])
    await userEvent.click(screen.getByRole('button', { name: 'Show used passages only' }))
    expect(rows()).toHaveLength(2)
  })

  it('shows every candidate, with no button, when none or all were used', () => {
    const [first, second, third] = trace().candidates
    const view = render(<TracePanel trace={trace({ candidates: [third] })} status="ready" />)
    expect(rows()).toHaveLength(1)
    expect(screen.queryByRole('button')).not.toBeInTheDocument()
    view.rerender(<TracePanel trace={trace({ candidates: [first, second] })} status="ready" />)
    expect(rows()).toHaveLength(2)
    expect(screen.queryByRole('button')).not.toBeInTheDocument()
  })

  it('names a cited candidate by its exhibit number', () => {
    render(<TracePanel trace={trace()} status="ready" citations={[citation(2)]} />)
    expect(within(rows()[0]).getByText('used')).toBeInTheDocument()
    expect(within(rows()[1]).getByText('Exhibit 2')).toBeInTheDocument()
    expect(within(rows()[1]).queryByText('used')).not.toBeInTheDocument()
  })

  it('gives first token, total and the answering model in one line above the table', () => {
    render(<TracePanel trace={trace()} status="ready" />)
    const line = screen.getByText(/^First token 8\.5 s/)
    expect(line).toHaveTextContent('First token 8.5 s · total 12.3 s · llama3.1:8b')
    expect(line.compareDocumentPosition(screen.getByRole('table'))).toBe(
      Node.DOCUMENT_POSITION_FOLLOWING,
    )
  })

  it('leaves a time that was not taken out of that line', () => {
    render(<TracePanel trace={trace({ timings: { total: 400 } })} status="ready" />)
    expect(screen.getByText(/^Total 400 ms · llama3\.1:8b$/)).toBeInTheDocument()
  })

  it('says so when a candidate’s document is gone', () => {
    const [first] = trace().candidates
    render(<TracePanel trace={trace({ candidates: [{ ...first, label: null }] })} status="ready" />)
    expect(within(rows()[0]).getByRole('rowheader')).toHaveTextContent('Removed document')
  })

  it('names a web page by the end of its address, keeping the whole of it on hover', () => {
    const [first] = trace().candidates
    const label = 'https://www.example.com/guide/transports/'
    render(<TracePanel trace={trace({ candidates: [{ ...first, label }] })} status="ready" />)
    expect(screen.getByText('transports')).toHaveAttribute('title', label)
  })

  const times = () =>
    [...screen.getByLabelText('Stage times').children].map((item) => [
      item.querySelector('dt')?.textContent,
      item.querySelector('dd')?.textContent,
    ])

  it('shows stage times in milliseconds or seconds', () => {
    render(<TracePanel trace={trace()} status="ready" />)
    expect(times()).toEqual([
      ['Question rewrite', '<1 ms'],
      ['Embed', '38 ms'],
      ['Dense search', '212 ms'],
      ['BM25 search', '41 ms'],
      ['Fuse', '<1 ms'],
      ['Fetch', '10 ms'],
      ['Rerank', '1.0 s'],
      ['First token', '8.5 s'],
      ['Total', '12.3 s'],
    ])
  })

  it('leaves out the stages that did not run', () => {
    const timings = { embed: 38, dense: 212, lexical: null, rerank: null, total: 400 }
    render(<TracePanel trace={trace({ timings })} status="ready" />)
    expect(times()).toEqual([
      ['Embed', '38 ms'],
      ['Dense search', '212 ms'],
      ['Total', '400 ms'],
    ])
  })

  it('names the models, the search and the tokens', () => {
    render(<TracePanel trace={trace()} status="ready" />)
    const models = screen.getByLabelText('Models and tokens')
    expect(models).toHaveTextContent('llama3.1:8b')
    expect(models).toHaveTextContent('minilm-l6-v2')
    expect(models).toHaveTextContent('ms-marco-MiniLM-L-6-v2')
    expect(models).toHaveTextContent('1,830 in · 212 out')
    expect(models).toHaveTextContent('Hybrid')
  })

  it('says when there was no reranker, and when tokens were not reported', () => {
    const models = { llm: 'llama3.1:8b', embedder: 'minilm-l6-v2', reranker: null }
    render(
      <TracePanel
        trace={trace({ models, tokens: { input: null, output: null }, retrieval_mode: 'dense' })}
        status="ready"
      />,
    )
    const list = screen.getByLabelText('Models and tokens')
    expect(list).toHaveTextContent('No reranker')
    expect(list).toHaveTextContent('Not reported')
    expect(list).toHaveTextContent('Dense only')
  })

  it('says when nothing was found', () => {
    render(<TracePanel trace={trace({ candidates: [] })} status="ready" />)
    expect(screen.getByText('No passage was found for this question.')).toBeInTheDocument()
    expect(screen.queryByRole('table')).not.toBeInTheDocument()
  })

  it('says how long traces are kept when this one is gone', () => {
    render(<TracePanel trace={null} status="gone" />)
    expect(screen.getByText(/Traces are kept for 30 days/)).toBeInTheDocument()
  })

  it('says when an answer has no trace', () => {
    render(<TracePanel trace={null} status="none" />)
    expect(screen.getByText(/No trace is stored for this answer/)).toBeInTheDocument()
  })

  it('shows that it is loading', () => {
    render(<TracePanel trace={null} status="loading" />)
    expect(screen.getByRole('status')).toHaveTextContent('Loading the trace')
  })
})
