import { fireEvent, render, screen } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { describe, expect, it, vi } from 'vitest'
import { Dialog } from './Dialog'

describe('Dialog', () => {
  it('has an accessible name equal to its title', () => {
    render(
      <Dialog open title="Delete project" onClose={() => {}}>
        This cannot be undone.
      </Dialog>,
    )
    expect(screen.getByRole('dialog', { name: 'Delete project' })).toBeInTheDocument()
  })

  it('calls onClose on Escape and leaves closing to the caller', async () => {
    const onClose = vi.fn()
    render(
      <Dialog open title="Delete project" onClose={onClose}>
        <button type="button">Delete</button>
      </Dialog>,
    )
    await userEvent.keyboard('{Escape}')
    expect(onClose).toHaveBeenCalledTimes(1)
    expect(screen.getByRole('dialog')).toBeInTheDocument()
  })

  it('calls onClose from the close button', async () => {
    const onClose = vi.fn()
    render(
      <Dialog open title="Delete project" onClose={onClose}>
        Body
      </Dialog>,
    )
    await userEvent.click(screen.getByRole('button', { name: 'Close' }))
    expect(onClose).toHaveBeenCalledTimes(1)
  })

  it('ignores a cancel event from a child, such as a dismissed file picker', () => {
    const onClose = vi.fn()
    render(
      <Dialog open title="Add a source" onClose={onClose}>
        <input type="file" aria-label="File" />
      </Dialog>,
    )
    fireEvent(screen.getByLabelText('File'), new Event('cancel', { bubbles: true }))
    expect(onClose).not.toHaveBeenCalled()
  })

  it('tells the caller when the browser closes it anyway', () => {
    const onClose = vi.fn()
    render(
      <Dialog open title="Delete project" onClose={onClose}>
        Body
      </Dialog>,
    )
    screen.getByRole<HTMLDialogElement>('dialog').close()
    expect(onClose).toHaveBeenCalledTimes(1)
  })

  it('is hidden when closed, and closing it does not call onClose', () => {
    const onClose = vi.fn()
    const dialog = (open: boolean) => (
      <Dialog open={open} title="Delete project" onClose={onClose}>
        Body
      </Dialog>
    )
    const { rerender } = render(dialog(false))
    expect(screen.queryByRole('dialog')).not.toBeInTheDocument()
    expect(screen.queryByText('Body')).not.toBeInTheDocument()
    rerender(dialog(true))
    expect(screen.getByRole('dialog')).toBeInTheDocument()
    rerender(dialog(false))
    expect(screen.queryByRole('dialog')).not.toBeInTheDocument()
    expect(onClose).not.toHaveBeenCalled()
  })
})
