import { fireEvent, render, screen, waitFor } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { useState } from 'react'
import { describe, expect, it, vi } from 'vitest'
import { ExhibitSheet, type Exhibit, type ExhibitSheetProps } from './ExhibitSheet'

const exhibit: Exhibit = {
  n: 1,
  label: 'rfc9110.pdf (page 151)',
  url: null,
  page: 151,
  headingPath: ['15 Status Codes', '15.3 Successful 2xx'],
  text: 'The request succeeded. A 204 response is terminated by the end of the header section.',
  active: true,
}

function show(props: Partial<ExhibitSheetProps> = {}) {
  const onSelect = vi.fn()
  const view = render(
    <ExhibitSheet
      numbers={[1, 2, 3]}
      selected={1}
      exhibit={exhibit}
      claim="A 204 response ends with the header section."
      status="ready"
      onSelect={onSelect}
      {...props}
    />,
  )
  return { ...view, onSelect }
}

describe('ExhibitSheet', () => {
  it('names the exhibit and shows its heading path and page', () => {
    show()
    expect(screen.getByRole('heading', { name: 'Exhibit 1 · rfc9110.pdf' })).toBeInTheDocument()
    expect(screen.getByText(/15 Status Codes › 15\.3 Successful 2xx/)).toHaveTextContent('p. 151')
  })

  it('names a web page by the end of its address, with the whole of it kept', () => {
    const label = 'https://example.com/docs/compatibility.md'
    show({ exhibit: { ...exhibit, label, url: label, page: null } })
    expect(
      screen.getByRole('heading', { name: 'Exhibit 1 · compatibility.md' }),
    ).toBeInTheDocument()
    expect(screen.getByText('compatibility.md', { exact: false })).toHaveAttribute('title', label)
    expect(screen.getByRole('link', { name: 'Open original' })).toHaveAttribute('href', label)
  })

  it('marks the closest matching sentence and says so', () => {
    const { container } = show()
    expect(container.querySelector('mark')).toHaveTextContent(
      'A 204 response is terminated by the end of the header section.',
    )
    expect(screen.getByText(/closest matching sentence/)).toBeInTheDocument()
    expect(container).not.toHaveTextContent('cited sentence')
  })

  it('shows a failure to load in place of the passage, with the tabs kept', () => {
    show({ exhibit: null, status: 'loading', failure: <p>Could not load</p> })
    expect(screen.getByRole('tabpanel')).toHaveTextContent('Could not load')
    expect(screen.queryByText('Loading the passage')).not.toBeInTheDocument()
    expect(screen.getAllByRole('tab')).toHaveLength(3)
  })

  it('says when no sentence stands out', () => {
    const { container } = show({ claim: 'Redirects are followed by default.' })
    expect(container.querySelector('mark')).toBeNull()
    expect(screen.getByText(/No single sentence stands out/)).toBeInTheDocument()
    expect(screen.queryByText(/closest matching sentence/)).not.toBeInTheDocument()
  })

  it('does not claim a mark that was not rendered', () => {
    // A footnote that nothing refers to is not rendered, so it cannot be marked.
    const { container } = show({
      exhibit: { ...exhibit, text: 'Body.\n\n[^1]: A 204 response ends with the header section.' },
    })
    expect(container.querySelector('mark')).toBeNull()
    expect(screen.queryByText(/closest matching sentence/)).not.toBeInTheDocument()
    expect(screen.getByText(/No single sentence stands out/)).toBeInTheDocument()
  })

  it('says when the source was removed and shows no passage', () => {
    show({ status: 'gone', exhibit: null })
    expect(screen.getByText('This source has since been removed')).toBeInTheDocument()
    expect(screen.getByRole('heading', { name: 'Exhibit 1' })).toBeInTheDocument()
    expect(screen.queryByText(/sentence/)).not.toBeInTheDocument()
  })

  it('shows loading, also for a passage that belongs to another number', () => {
    show({ selected: 2 })
    expect(screen.getByRole('status')).toHaveTextContent('Loading the passage')
    expect(screen.queryByText(/The request succeeded/)).not.toBeInTheDocument()
  })

  it('says when the source changed since the answer', () => {
    show({ exhibit: { ...exhibit, active: false } })
    expect(screen.getByText('This source has changed since the answer')).toBeInTheDocument()
    expect(screen.getByText(/The request succeeded/)).toBeInTheDocument()
  })

  it('links to the original only for http(s) urls', () => {
    const link = () => screen.queryByRole('link', { name: 'Open original' })
    const first = show({ exhibit: { ...exhibit, url: 'https://example.com/a' } })
    expect(link()).toHaveAttribute('href', 'https://example.com/a')
    expect(link()).toHaveAttribute('rel', 'noreferrer noopener')
    first.unmount()
    for (const url of [null, 'javascript:alert(1)', '/relative', 'file:///etc/passwd']) {
      const view = show({ exhibit: { ...exhibit, url } })
      expect(link()).not.toBeInTheDocument()
      view.unmount()
    }
  })

  it('has a labelled tab per exhibit, one in the tab order, controlling the panel', async () => {
    const { onSelect } = show()
    expect(screen.getByRole('tablist', { name: 'Exhibits' })).toHaveAttribute(
      'aria-orientation',
      'vertical',
    )
    const tabs = screen.getAllByRole('tab')
    expect(tabs.map((t) => t.getAttribute('aria-label'))).toEqual([
      'Exhibit 1',
      'Exhibit 2',
      'Exhibit 3',
    ])
    expect(tabs.map((t) => t.tabIndex)).toEqual([0, -1, -1])
    expect(tabs[0]).toHaveAttribute('aria-selected', 'true')
    const panel = screen.getByRole('tabpanel', { name: 'Exhibit 1' })
    expect(tabs[0]).toHaveAttribute('aria-controls', panel.id)
    await userEvent.click(tabs[2])
    expect(onSelect).toHaveBeenCalledWith(3)
  })

  it('moves between tabs with the arrow keys, Home and End', async () => {
    function Harness() {
      const [selected, setSelected] = useState(1)
      return (
        <ExhibitSheet
          numbers={[1, 2, 3]}
          selected={selected}
          exhibit={null}
          claim=""
          status="loading"
          onSelect={setSelected}
        />
      )
    }
    render(<Harness />)
    const tab = (n: number) => screen.getByRole('tab', { name: `Exhibit ${n}` })
    const expectOn = (n: number) => {
      expect(tab(n)).toHaveFocus()
      expect(tab(n)).toHaveAttribute('aria-selected', 'true')
    }
    await userEvent.tab()
    expectOn(1)
    await userEvent.keyboard('{ArrowDown}')
    expectOn(2)
    await userEvent.keyboard('{ArrowRight}')
    expectOn(3)
    await userEvent.keyboard('{ArrowDown}')
    expectOn(1)
    await userEvent.keyboard('{ArrowUp}')
    expectOn(3)
    await userEvent.keyboard('{Home}')
    expectOn(1)
    await userEvent.keyboard('{End}')
    expectOn(3)
    await userEvent.keyboard('{ArrowLeft}')
    expectOn(2)
  })

  it('offers Close only when it can be closed', async () => {
    const first = show()
    expect(screen.queryByRole('button', { name: 'Close' })).not.toBeInTheDocument()
    first.unmount()
    const onClose = vi.fn()
    show({ onClose })
    await userEvent.click(screen.getByRole('button', { name: 'Close' }))
    expect(onClose).toHaveBeenCalled()
  })
})

describe('ExhibitSheet with its tabs across the top', () => {
  it('is a horizontal tab list that the arrow keys still move through', async () => {
    const { onSelect } = show({ tabs: 'top' })
    expect(screen.getByRole('tablist')).toHaveAttribute('aria-orientation', 'horizontal')
    screen.getByRole('tab', { name: 'Exhibit 1' }).focus()
    await userEvent.keyboard('{ArrowRight}')
    expect(onSelect).toHaveBeenCalledWith(2)
  })

  it('reads another exhibit from its top', () => {
    const props: ExhibitSheetProps = {
      numbers: [1, 2],
      selected: 1,
      exhibit,
      claim: '',
      status: 'ready',
      onSelect: () => {},
      tabs: 'top',
    }
    const view = render(<ExhibitSheet {...props} />)
    const panel = screen.getByRole('tabpanel')
    let top = 300
    Object.defineProperty(panel, 'scrollTop', {
      configurable: true,
      get: () => top,
      set: (value: number) => (top = value),
    })
    view.rerender(<ExhibitSheet {...props} selected={2} exhibit={{ ...exhibit, n: 2 }} />)
    expect(top).toBe(0)
  })

  it('opens a long passage at the marked sentence', async () => {
    const rect = (top: number) => ({ top, bottom: top + 20 }) as DOMRect
    // The panel is 400 px tall from the top of the screen; the mark is far below it.
    vi.spyOn(Element.prototype, 'getBoundingClientRect').mockImplementation(function (
      this: Element,
    ) {
      return rect(this.tagName === 'MARK' ? 900 : 0)
    })
    vi.spyOn(Element.prototype, 'clientHeight', 'get').mockReturnValue(400)
    show({ tabs: 'top' })
    // Brought up above the label, with a third of the box below it for what follows.
    await waitFor(() => expect(screen.getByRole('tabpanel').scrollTop).toBeCloseTo(920 - (400 - 44) + 400 / 3, 0))
  })

  it('keeps the sentence above a label that wraps to two lines', async () => {
    vi.spyOn(Element.prototype, 'getBoundingClientRect').mockImplementation(function (
      this: Element,
    ) {
      const top = this.tagName === 'MARK' ? 900 : 0
      return { top, bottom: top + 20 } as DOMRect
    })
    vi.spyOn(Element.prototype, 'clientHeight', 'get').mockReturnValue(400)
    vi.spyOn(HTMLElement.prototype, 'offsetHeight', 'get').mockImplementation(function (
      this: HTMLElement,
    ) {
      return this.hasAttribute('data-foot') ? 60 : 0
    })
    show({ tabs: 'top' })
    await waitFor(() =>
      expect(screen.getByRole('tabpanel').scrollTop).toBeCloseTo(920 - (400 - 60) + 400 / 3, 0),
    )
  })

  it('waits for the serif before it measures where the marked sentence is', async () => {
    let arrive = () => {}
    const ready = new Promise<void>((resolve) => (arrive = () => resolve()))
    Object.defineProperty(document, 'fonts', {
      configurable: true,
      value: { status: 'loading', ready },
    })
    const measured = vi.spyOn(Element.prototype, 'getBoundingClientRect')
    show({ tabs: 'top' })
    await new Promise((resolve) => requestAnimationFrame(resolve))
    expect(measured).not.toHaveBeenCalled()

    arrive()
    await waitFor(() => expect(measured).toHaveBeenCalled())
    delete (document as { fonts?: unknown }).fonts
  })

  it('rules off its heading only while the passage is scrolled under it', () => {
    show({ tabs: 'top' })
    const panel = screen.getByRole('tabpanel')
    const heading = screen.getByRole('heading', { name: /^Exhibit 1/ }).parentElement!
      .parentElement!
    expect(heading).not.toHaveAttribute('data-scrolled')

    panel.scrollTop = 120
    fireEvent.scroll(panel)
    expect(heading).toHaveAttribute('data-scrolled')

    panel.scrollTop = 0
    fireEvent.scroll(panel)
    expect(heading).not.toHaveAttribute('data-scrolled')
  })

  it('is vertical beside the sheet by default', () => {
    show()
    expect(screen.getByRole('tablist')).toHaveAttribute('aria-orientation', 'vertical')
  })
})
