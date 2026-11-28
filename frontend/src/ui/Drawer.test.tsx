import { fireEvent, render, screen } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { useRef, useState } from 'react'
import { describe, expect, it, vi } from 'vitest'
import { Drawer, type DrawerProps } from './Drawer'

function Opened(props: Partial<DrawerProps>) {
  const [open, setOpen] = useState(false)
  const opener = useRef<HTMLButtonElement>(null)
  return (
    <>
      <button ref={opener} type="button" onClick={() => setOpen(true)}>
        Open
      </button>
      <Drawer
        side="bottom"
        label="Exhibit"
        open={open}
        onClose={() => setOpen(false)}
        returnFocus={() => opener.current}
        {...props}
      >
        <button type="button">First</button>
        <button type="button" data-start>
          Second
        </button>
      </Drawer>
    </>
  )
}

const open = () => userEvent.click(screen.getByRole('button', { name: 'Open' }))

describe('Drawer', () => {
  it('is a named dialog that renders its content only while open', async () => {
    render(<Opened />)
    expect(screen.queryByText('First')).not.toBeInTheDocument()
    await open()
    expect(screen.getByRole('dialog', { name: 'Exhibit' })).toContainElement(
      screen.getByText('First'),
    )
  })

  it('moves focus to the asked element, and back on Escape', async () => {
    render(<Opened initialFocus="[data-start]" />)
    await open()
    expect(screen.getByRole('button', { name: 'Second' })).toHaveFocus()
    await userEvent.keyboard('{Escape}')
    expect(screen.queryByRole('dialog')).not.toBeInTheDocument()
    expect(screen.getByRole('button', { name: 'Open' })).toHaveFocus()
  })

  it('does not take focus before it was ever opened', () => {
    const returnFocus = vi.fn()
    render(<Opened returnFocus={returnFocus} />)
    expect(returnFocus).not.toHaveBeenCalled()
  })

  it('closes on a tap outside, not on one inside', async () => {
    render(<Opened />)
    await open()
    fireEvent.click(screen.getByText('First'))
    expect(screen.getByRole('dialog')).toBeInTheDocument()
    // A click on the backdrop is reported as a click on the dialog itself.
    fireEvent.click(screen.getByRole('dialog'))
    expect(screen.queryByRole('dialog')).not.toBeInTheDocument()
  })
})
