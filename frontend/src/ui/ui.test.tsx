import { render, screen } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { describe, expect, it, vi } from 'vitest'
import { Button } from './Button'
import { EmptyState } from './EmptyState'
import { Field } from './Field'
import { Notice } from './Notice'

describe('Button', () => {
  it('cannot be pressed while busy, and keeps its name and focus', async () => {
    const onClick = vi.fn()
    const onSubmit = vi.fn((event: { preventDefault: () => void }) => event.preventDefault())
    const form = (busy: boolean) => (
      <form onSubmit={onSubmit}>
        <Button type="submit" busy={busy} onClick={onClick}>
          Send
        </Button>
      </form>
    )
    const { rerender } = render(form(false))
    const button = screen.getByRole('button', { name: 'Send' })
    button.focus()
    rerender(form(true))
    // A natively disabled button would drop the keyboard user's place.
    expect(button).toBeEnabled()
    expect(button).toHaveFocus()
    expect(button).toHaveAttribute('aria-disabled', 'true')
    expect(button).toHaveAttribute('aria-busy', 'true')
    await userEvent.click(button)
    await userEvent.keyboard('{Enter}')
    expect(onClick).not.toHaveBeenCalled()
    expect(onSubmit).not.toHaveBeenCalled()
  })
})

describe('Field', () => {
  it('labels its control and describes it with the hint', () => {
    render(
      <Field label="Project name" hint="Shown in the rail.">
        <input />
      </Field>,
    )
    const input = screen.getByRole('textbox', { name: 'Project name' })
    expect(input).toHaveAccessibleDescription('Shown in the rail.')
    expect(input).not.toHaveAttribute('aria-invalid')
  })

  it('marks the control invalid and announces the error', () => {
    render(
      <Field label="Address" hint="A web page." error="Enter a full address.">
        <input />
      </Field>,
    )
    const input = screen.getByRole('textbox', { name: 'Address' })
    expect(input).toHaveAttribute('aria-invalid', 'true')
    expect(input).toHaveAccessibleDescription('A web page. Enter a full address.')
    expect(screen.getByRole('alert')).toHaveTextContent('Enter a full address.')
  })

  it('keeps an id the control already has', () => {
    render(
      <Field label="Name">
        <input id="name" />
      </Field>,
    )
    expect(screen.getByRole('textbox', { name: 'Name' })).toHaveAttribute('id', 'name')
  })
})

describe('Notice', () => {
  it('announces an error as an alert and offers its action', () => {
    render(
      <Notice tone="error" title="Couldn't reach the server" action={<Button>Try again</Button>}>
        Check your connection.
      </Notice>,
    )
    expect(screen.getByRole('alert')).toHaveTextContent("Couldn't reach the server")
    expect(screen.getByRole('button', { name: 'Try again' })).toBeInTheDocument()
  })

  it.each(['info', 'warn'] as const)('announces %s politely', (tone) => {
    render(<Notice tone={tone} title="Traces expire after 30 days" />)
    expect(screen.getByRole('status')).toHaveTextContent('Traces expire after 30 days')
  })
})

describe('EmptyState', () => {
  it('says what to do next', () => {
    render(
      <EmptyState title="No sources yet" action={<Button>Add a source</Button>}>
        Add a web page or a file to ask about it.
      </EmptyState>,
    )
    expect(screen.getByRole('heading', { name: 'No sources yet' })).toBeInTheDocument()
    expect(screen.getByRole('button', { name: 'Add a source' })).toBeInTheDocument()
  })
})
