import { render } from '@testing-library/react'
import { describe, expect, it } from 'vitest'
import { Passage } from './Passage'

function show(text: string, from?: string, to = from) {
  const range =
    from === undefined
      ? null
      : { start: text.indexOf(from), end: text.indexOf(to as string) + (to as string).length }
  const { container } = render(<Passage text={text} range={range} />)
  const marked = () => [...container.querySelectorAll('mark')].map((m) => m.textContent).join('')
  return { container, marked }
}

describe('Passage', () => {
  it('marks exactly the range', () => {
    expect(show('Before. The marked one. After.', 'The marked one.').marked()).toBe(
      'The marked one.',
    )
  })

  it('marks across emphasis, code and links inside one block', () => {
    const text = 'No. The **pool** keeps `open` [sockets](https://x.test) around. Yes.'
    const { marked, container } = show(text, 'The **pool**', 'around.')
    expect(marked()).toBe('The pool keeps open sockets around.')
    expect(container.querySelector('strong mark')).toHaveTextContent('pool')
    expect(container.querySelector('mark code')).toHaveTextContent('open')
  })

  it('marks a sentence holding a bare address', () => {
    const text = 'No. Write to ops@example.com or see www.example.com/a for limits. Yes.'
    const { marked } = show(text, 'Write', 'limits.')
    expect(marked()).toBe('Write to ops@example.com or see www.example.com/a for limits.')
  })

  it('keeps text that sits between two comments', () => {
    const { container } = show('<!-- image --> Important warning text. <!-- end -->')
    expect(container).toHaveTextContent('Important warning text.')
  })

  it('marks nothing when the range crosses a block boundary', () => {
    const { container } = show('First block.\n\nSecond block.', 'block.', 'Second')
    expect(container.querySelector('mark')).toBeNull()
    expect(container).toHaveTextContent('First block.')
    expect(container).toHaveTextContent('Second block.')
  })

  it('marks nothing inside a code block', () => {
    expect(show('```\ncode here\n```', 'code here').container.querySelector('mark')).toBeNull()
  })

  it('has no exhibit buttons and runs no HTML', () => {
    const { container } = show('Value [1] is <script>alert(1)</script> here.\n\n<!-- image -->')
    expect(container.querySelector('button, script, img')).toBeNull()
    expect(container).toHaveTextContent('Value [1] is <script>alert(1)</script> here.')
    expect(container).not.toHaveTextContent('image')
  })
})
