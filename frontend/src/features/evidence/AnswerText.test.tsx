import { render, screen } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { useState } from 'react'
import { describe, expect, it, vi } from 'vitest'
import type { Schema } from '@/api/client'
import { AnswerText } from './AnswerText'

const cite = (n: number): Schema['CitationOut'] => ({
  n,
  chunk_id: `c${n}`,
  document_id: `d${n}`,
  label: `Doc ${n}`,
  heading_path: [],
})

function show(content: string, numbers = [1], active: number | null = null) {
  const onOpen = vi.fn()
  const view = render(
    <AnswerText content={content} citations={numbers.map(cite)} active={active} onOpen={onOpen} />,
  )
  return { ...view, onOpen }
}

const markers = () => screen.queryAllByRole('button', { name: /^Exhibit / })

describe('AnswerText', () => {
  it('turns only real markers into buttons', async () => {
    const { container, onOpen } = show('x [1] and arr[1] and `y[1]`')
    const button = screen.getByRole('button', { name: 'Exhibit 1' })
    expect(markers()).toHaveLength(1)
    expect(container).toHaveTextContent('arr[1]')
    expect(container.querySelector('code')).toHaveTextContent('y[1]')
    await userEvent.click(button)
    expect(onOpen).toHaveBeenCalledWith(1)
  })

  it('leaves a number without a citation as text', () => {
    const { container } = show('Claim [7].')
    expect(markers()).toHaveLength(0)
    expect(container).toHaveTextContent('Claim [7].')
  })

  it('keeps an uncited group exactly as written', () => {
    const { container } = show('See [10,20] and [007] and [3 ,  4].')
    expect(markers()).toHaveLength(0)
    expect(container.querySelector('p')?.textContent).toBe('See [10,20] and [007] and [3 ,  4].')
  })

  it('keeps the uncited numbers of a mixed group as written', () => {
    const { container } = show('Claim [1,007].')
    expect(markers()).toHaveLength(1)
    expect(container).toHaveTextContent('[007]')
  })

  it('has no buttons before the citations arrive', () => {
    const { container } = show('Claim [1].', [])
    expect(markers()).toHaveLength(0)
    expect(container).toHaveTextContent('Claim [1].')
  })

  it('splits a group into one button per exhibit and keeps unknown numbers', () => {
    const { container } = show('Claim [1, 2] and [2, 9].', [1, 2])
    expect(markers().map((b) => b.getAttribute('aria-label'))).toEqual([
      'Exhibit 1',
      'Exhibit 2',
      'Exhibit 2',
    ])
    expect(container).toHaveTextContent('[9]')
  })

  it('leaves fenced code and link text alone', () => {
    show('```\n[1]\n```\n\n~~~\n[1]\n~~~\n\n[see [1]](https://example.com)')
    expect(markers()).toHaveLength(0)
  })

  it('treats table cells like the backend does', () => {
    show('| a | b |\n| - | - |\n| arr[1] | yes [1] |')
    expect(markers()).toHaveLength(1)
  })

  it('does not read "[1]: ..." as a link definition', () => {
    const { container } = show('Claim [1].\n\n[1]: RFC9110')
    expect(markers()).toHaveLength(2)
    expect(container).toHaveTextContent('RFC9110')
  })

  const drawn = () => markers().map((b) => b.textContent)

  it('writes "Exhibit n" for a marker that opens a sentence', () => {
    show('[1] states that it can.\n\nIt is on by default. [2] also `says` so.', [1, 2])
    expect(drawn()).toEqual(['Exhibit 1', 'Exhibit 2'])
  })

  it('keeps the bare number for a marker inside or after a sentence', () => {
    show(
      'As [1] says, it can [1].\n\nIt can.[1] It ends. [1] It stops.\n\n**See** [1] and more, e.g. [1] here.',
    )
    expect(drawn()).toEqual(['1', '1', '1', '1', '1', '1'])
  })

  it('reads past inline code and other markers to see what follows', () => {
    show('[1] `follow_redirects` does it.\n\n[1] [2] say so.\n\n[1].', [1, 2])
    expect(drawn()).toEqual(['Exhibit 1', 'Exhibit 1', 'Exhibit 2', '1'])
  })

  it('marks the active exhibit as pressed', () => {
    show('A [1] B [2].', [1, 2], 2)
    expect(screen.getByRole('button', { name: 'Exhibit 2' })).toHaveAttribute(
      'aria-pressed',
      'true',
    )
    expect(screen.getByRole('button', { name: 'Exhibit 1' })).toHaveAttribute(
      'aria-pressed',
      'false',
    )
  })

  it('keeps focus on a marker when opening it re-renders the answer', async () => {
    function Harness() {
      const [active, setActive] = useState<number | null>(null)
      return (
        <AnswerText content="A [1]." citations={[cite(1)]} active={active} onOpen={setActive} />
      )
    }
    render(<Harness />)
    const button = screen.getByRole('button', { name: 'Exhibit 1' })
    await userEvent.click(button)
    expect(button).toHaveAttribute('aria-pressed', 'true')
    expect(button).toHaveFocus()
  })

  it('shows raw HTML as text and runs nothing', () => {
    const { container } = show('<img src=x onerror=alert(1)>\n\n<div>[1]</div>\n\nSend <token>.')
    expect(container.querySelector('img')).toBeNull()
    expect(container.querySelector('[onerror]')).toBeNull()
    expect(container).toHaveTextContent('<img src=x onerror=alert(1)>')
    expect(container).toHaveTextContent('Send <token>.')
    expect(markers()).toHaveLength(0)
  })

  it('never loads an image', () => {
    const { container } = show('![diagram](https://tracker.example/p.png)')
    expect(container.querySelector('img')).toBeNull()
    expect(container).toHaveTextContent('diagram')
  })

  it('opens links safely and drops unsafe or relative ones', () => {
    show('[ok](https://example.com) [bad](javascript:alert(1)) [rel](../a.md)')
    const links = screen.getAllByRole('link')
    expect(links).toHaveLength(1)
    expect(links[0]).toHaveAttribute('href', 'https://example.com')
    expect(links[0]).toHaveAttribute('rel', 'noreferrer noopener')
    expect(links[0]).toHaveAttribute('target', '_blank')
  })

  it('does not let headings join the page outline above h3', () => {
    show('# Big\n\n## Smaller')
    expect(screen.getByRole('heading', { name: 'Big' }).tagName).toBe('H3')
    expect(screen.getByRole('heading', { name: 'Smaller' }).tagName).toBe('H4')
  })

  it('puts wide tables and code in their own scrolling box', () => {
    const { container } = show('| a |\n| - |\n| b |\n\n```\nlong line\n```')
    expect(container.querySelector('.markdown-table > table')).not.toBeNull()
    expect(container.querySelector('.markdown-table')).toHaveAttribute('tabindex', '0')
    expect(container.querySelector('pre')).toHaveAttribute('tabindex', '0')
  })
})
