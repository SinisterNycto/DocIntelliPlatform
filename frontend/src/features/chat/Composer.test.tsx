import { render, screen } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { describe, expect, it, vi } from 'vitest'
import { Composer } from './Composer'

function show(onSend = vi.fn(async (_content: string) => true), running = false) {
  render(<Composer onSend={onSend} running={running} />)
  const box = screen.getByRole<HTMLTextAreaElement>('textbox', {
    name: 'Your question',
  })
  const send = screen.getByRole('button', { name: 'Send' })
  return { onSend, box, send, user: userEvent.setup() }
}

describe('Composer', () => {
  it('sends on Enter and clears once the question was taken', async () => {
    const { onSend, box, user } = show()
    await user.type(box, 'What is a 204?{Enter}')
    expect(onSend).toHaveBeenCalledWith('What is a 204?')
    expect(box).toHaveValue('')
  })

  it('adds a line on Shift+Enter', async () => {
    const { onSend, box, user } = show()
    await user.type(box, 'one{Shift>}{Enter}{/Shift}two')
    expect(onSend).not.toHaveBeenCalled()
    expect(box).toHaveValue('one\ntwo')
  })

  it('keeps the question when it was not taken', async () => {
    const { box, send, user } = show(vi.fn(async () => false))
    await user.type(box, 'Again?')
    await user.click(send)
    expect(box).toHaveValue('Again?')
    expect(box).toHaveFocus()
  })

  it('keeps what was typed while the question was on its way', async () => {
    let take!: (taken: boolean) => void
    const { box, user } = show(vi.fn(() => new Promise<boolean>((resolve) => (take = resolve))))
    await user.type(box, 'First{Enter}')
    await user.type(box, ' and second')
    take(true)
    await Promise.resolve()
    expect(box).toHaveValue('First and second')
  })

  it('does not send blank text, or anything while a reply runs', async () => {
    const idle = show()
    expect(idle.send).toBeDisabled()
    await idle.user.type(idle.box, '   {Enter}')
    expect(idle.onSend).not.toHaveBeenCalled()
  })

  it('is disabled while a reply runs, but can be typed in', async () => {
    const { onSend, box, send, user } = show(undefined, true)
    await user.type(box, 'next one{Enter}')
    expect(send).toBeDisabled()
    expect(onSend).not.toHaveBeenCalled()
    expect(box).toHaveValue('next one')
  })

  it('stops at 4000 characters and says so', async () => {
    const { box, user } = show()
    expect(box).toHaveAttribute('maxlength', '4000')
    await user.click(box)
    await user.paste('x'.repeat(4010))
    expect(box.value).toHaveLength(4000)
    expect(screen.getByText('4000 of 4000 characters')).toBeInTheDocument()
  })
})
