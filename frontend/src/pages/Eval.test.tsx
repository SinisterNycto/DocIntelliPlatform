// A public page: no API client, no queries, no Clerk and no request.
import { render, screen, within } from '@testing-library/react'
import { MemoryRouter } from 'react-router-dom'
import { beforeEach, describe, expect, it, vi } from 'vitest'
import Eval from './Eval'

vi.mock('@clerk/clerk-react', () => {
  throw new Error('the eval page must not load Clerk')
})
vi.mock('@/api/client', () => {
  throw new Error('the eval page must not load the API client')
})
vi.mock('@/api/queries', () => {
  throw new Error('the eval page must not load the queries')
})

const fetch = vi.fn()

beforeEach(() => {
  vi.stubGlobal('fetch', fetch)
  render(
    <MemoryRouter>
      <Eval />
    </MemoryRouter>,
  )
})

const table = (name: string) => screen.getByRole('table', { name })
const text = (cells: HTMLElement[]) => cells.map((cell) => cell.textContent)

function row(tableName: string, heading: RegExp) {
  const found = within(table(tableName))
    .getAllByRole('row')
    .find((item) => heading.test(item.querySelector('th')?.textContent ?? ''))
  if (!found) throw new Error(`no row ${heading} in ${tableName}`)
  return text(within(found).getAllByRole('cell'))
}

const page = () => screen.getByRole('main').textContent

describe('eval page', () => {
  it('shows v1 and v2 side by side', () => {
    const name = 'v1 and v2 over all questions'
    expect(text(within(table(name)).getAllByRole('columnheader'))).toEqual(['Measure', 'v1', 'v2'])
    expect(row(name, /^Recall@5/)).toEqual(['0.907', '0.964'])
    expect(row(name, /^MRR/)).toEqual(['0.732', '0.948'])
    expect(row(name, /^Correctness/)).toEqual(['0.827', '0.957'])
    expect(row(name, /^Faithfulness/)).toEqual(['0.970', '0.986'])
    expect(row(name, /^Refusal accuracy/)).toEqual(['1.000', '1.000'])
    expect(row(name, /^False refusals/)).toEqual(['14.7%', '1.4%'])
    expect(row(name, /^Questions with no answer/)).toEqual(['0', '5'])
  })

  it('shows each corpus for both runs', () => {
    const corpora = within(table('Scores by corpus')).getAllByRole('rowgroup').slice(1)
    const rows = corpora.map((group) =>
      within(group)
        .getAllByRole('row')
        .map((item) => text([...item.querySelectorAll<HTMLElement>('th, td')])),
    )
    expect(rows).toEqual([
      [
        ['Company handbook (fictional)'],
        ['v1', '1.000', '0.841', '0.940', '0.986', '1.000', '4.0%', '0'],
        ['v2', '1.000', '1.000', '0.978', '1.000', '1.000', '0.0%', '2'],
      ],
      [
        ['httpx documentation'],
        ['v1', '0.940', '0.710', '0.940', '0.976', '1.000', '4.0%', '0'],
        ['v2', '1.000', '0.979', '1.000', '1.000', '1.000', '0.0%', '1'],
      ],
      [
        ['RFC 9110 (HTTP semantics)'],
        ['v1', '0.780', '0.645', '0.600', '0.935', '1.000', '36.0%', '0'],
        ['v2', '0.891', '0.862', '0.891', '0.955', '1.000', '4.3%', '2'],
      ],
    ])
  })

  it('states the limits of the numbers', () => {
    expect(page()).toContain(
      'In both v1 and v2 the judge is the model that wrote the answers (gemma-4-26b-a4b-it)',
    )
    expect(page()).toContain('not checked by hand')
    expect(page()).toContain('5 of 90 questions got no answer in the v2 run')
    expect(page()).toContain('left out of the quality scores')
    expect(page()).toContain('the app’s local default is llama3.1:8b')
    expect(page()).toContain('chosen on the same questions')
    expect(page()).toContain('all 75 answerable questions: recall@5 0.967, MRR 0.951')
    expect(page()).toContain('with no answers written or judged')
    // From results.md: retrieval is scored with the labelled standalone question.
    expect(page()).toContain('a labelled, standalone form of each follow-up question')
    expect(page()).toContain('they leave out the app’s own rewriting of follow-ups')
    expect(page()).not.toContain('hand-written')
    expect(page()).toContain(
      'The v2 and streaming runs were made before later code review fixes and were not re-run.',
    )
  })

  it('shows the streaming run and its missed target', () => {
    expect(page()).toContain('30 questions from the company handbook only')
    expect(page()).toContain('written by llama3.1:8b and judged by gemma-4-26b-a4b-it')
    expect(page()).toContain(
      'A judge other than the writer limits self-preference bias but does not remove it.',
    )
    expect(page()).toContain('This run’s labels were not checked by hand either.')
    expect(page()).toContain(
      'The first-token target was missed: 95th percentile 12.3 s, target under 6 s.',
    )
    expect(page()).toContain('Low Power Mode')
    expect(row('Streaming response times', /^First token/)).toEqual(['8.5 s', '12.3 s'])
    expect(row('Streaming response times', /^Whole answer/)).toEqual(['12.8 s', '20.3 s'])
    expect(page()).toContain(
      'correctness 0.940, faithfulness 0.986, refusal accuracy 1.000, false refusals 4.0%',
    )
  })

  it('keeps wide tables inside a scrolling box that the keyboard can reach', () => {
    for (const item of screen.getAllByRole('table')) {
      const box = item.parentElement!
      expect(box).toHaveClass('overflow-x-auto')
      expect(box).toHaveAttribute('tabindex', '0')
      expect(box).toHaveAccessibleName()
    }
  })

  it('asks nothing of the backend', () => {
    expect(fetch).not.toHaveBeenCalled()
    expect(screen.getByRole('link', { name: 'DocIntelli' })).toHaveAttribute('href', '/')
  })
})
