import { render, screen, within } from '@testing-library/react'
import { describe, expect, it } from 'vitest'
import { trace } from '@/features/chat/fixtures'
import { TracePanel } from './TracePanel'

const cells = (row: HTMLElement) =>
  within(row)
    .getAllByRole('cell')
    .map((cell) => cell.textContent)

const rows = () => within(screen.getByRole('table')).getAllByRole('row').slice(1)

describe('TracePanel', () => {
  it('shows the standalone question that was searched for', () => {
    render(<TracePanel trace={trace()} status="ready" />)
    expect(screen.getByText('Searched for')).toBeInTheDocument()
    expect(screen.getByText('Which status codes forbid a body?')).toBeInTheDocument()
  })

  it('has one row per candidate with its ranks and scores', () => {
    render(<TracePanel trace={trace()} status="ready" />)
    const headers = screen.getAllByRole('columnheader').map((h) => h.textContent)
    expect(headers).toEqual(['Passage', 'Dense', 'BM25', 'Fused', 'Rerank', 'Final'])
    expect(rows()).toHaveLength(3)
    expect(within(rows()[0]).getByRole('rowheader')).toHaveTextContent('Section 1')
    expect(cells(rows()[0])).toEqual(['1', '2', '0.033', '8.41', '1'])
  })

  it('marks the candidates that were used', () => {
    render(<TracePanel trace={trace()} status="ready" />)
    const used = rows().map((row) => within(row).queryByText('used') !== null)
    expect(used).toEqual([true, true, false])
  })

  it('writes a missing rank or score as a dash', () => {
    render(<TracePanel trace={trace()} status="ready" />)
    expect(cells(rows()[1])).toEqual(['2', '–', '0.033', '-3.20', '2'])
    expect(cells(rows()[2])).toEqual(['–', '4', '–', '–', '–'])
  })

  it('says so when a candidate’s document is gone', () => {
    const [first] = trace().candidates
    render(<TracePanel trace={trace({ candidates: [{ ...first, label: null }] })} status="ready" />)
    expect(within(rows()[0]).getByRole('rowheader')).toHaveTextContent('Removed document')
  })

  it('drops the scheme from a web address, keeping the whole of it on hover', () => {
    const [first] = trace().candidates
    const label = 'https://www.example.com/guide/transports/'
    render(<TracePanel trace={trace({ candidates: [{ ...first, label }] })} status="ready" />)
    expect(screen.getByText('example.com/guide/transports/')).toHaveAttribute('title', label)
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
