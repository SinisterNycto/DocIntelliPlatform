import { render, screen } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { describe, expect, it, vi } from 'vitest'
import type { Schema } from '@/api/client'
import { ExhibitList } from './ExhibitList'

const citations: Schema['CitationOut'][] = [
  {
    n: 2,
    chunk_id: 'c2',
    document_id: 'd',
    label: 'rfc9110.pdf (page 151)',
    page: 151,
    heading_path: [],
  },
  {
    n: 1,
    chunk_id: 'c1',
    document_id: 'e',
    label: 'https://example.com/guide',
    page: null,
    heading_path: [],
  },
]

describe('ExhibitList', () => {
  it('lists each exhibit with its source and page, in the order given', () => {
    render(<ExhibitList citations={citations} active={null} onOpen={() => {}} />)
    const rows = screen.getAllByRole('button')
    expect(rows[0]).toHaveTextContent(/Exhibit 2.*rfc9110\.pdf.*p\. 151/)
    expect(rows[0]).not.toHaveTextContent('(page 151)')
    expect(rows[1]).toHaveTextContent(/Exhibit 1.*guide/)
    expect(rows[1]).not.toHaveTextContent('https://')
    expect(rows[1]).not.toHaveTextContent('p.')
  })

  it('keeps the whole of a shortened web address on hover', () => {
    render(<ExhibitList citations={citations} active={null} onOpen={() => {}} />)
    expect(screen.getByText('guide')).toHaveAttribute('title', 'https://example.com/guide')
    expect(screen.getByText(/rfc9110\.pdf/)).not.toHaveAttribute('title')
  })

  it('opens an exhibit and shows which is active', async () => {
    const onOpen = vi.fn()
    render(<ExhibitList citations={citations} active={1} onOpen={onOpen} />)
    await userEvent.click(screen.getByRole('button', { name: /Exhibit 2/ }))
    expect(onOpen).toHaveBeenCalledWith(2)
    expect(screen.getByRole('button', { name: /Exhibit 1/ })).toHaveAttribute(
      'aria-pressed',
      'true',
    )
  })

  it('adds the section stored with a citation', () => {
    const stored = [{ ...citations[0], heading_path: ['Timeouts', 'Setting timeouts'] }]
    render(<ExhibitList citations={stored} active={null} onOpen={() => {}} />)
    expect(screen.getByRole('button')).toHaveTextContent('Timeouts › Setting timeouts')
  })

  it('adds the section of a passage it already has', () => {
    render(
      <ExhibitList
        citations={citations}
        passages={[{ chunk_id: 'c2', heading_path: ['15 Status Codes', '15.3 Successful 2xx'] }]}
        active={null}
        onOpen={() => {}}
      />,
    )
    const rows = screen.getAllByRole('button')
    expect(rows[0]).toHaveTextContent('15 Status Codes › 15.3 Successful 2xx')
    expect(rows[1]).not.toHaveTextContent('›')
  })

  it('renders nothing without citations', () => {
    const { container } = render(<ExhibitList citations={[]} active={null} onOpen={() => {}} />)
    expect(container).toBeEmptyDOMElement()
  })
})
