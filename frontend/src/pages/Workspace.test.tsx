import { act, fireEvent, screen, waitFor, within } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { describe, expect, it, vi } from 'vitest'
import type { Schema } from '@/api/client'
import {
  answerMessage,
  chunk,
  citation,
  exchange,
  passage,
  project,
  thread,
  trace,
  userMessage,
} from '@/features/chat/fixtures'
import { NOT_FOUND, NO_DOCUMENTS } from '@/features/chat/turn'
import { document as doc, source } from '@/features/sources/fixtures'
import { fakeApi, json, type Routes } from '@/test/fakeApi'
import { fakeStream } from '@/test/fakeStream'
import { renderRoute } from '@/test/render'
import { screenWidth } from '@/test/screen'

vi.mock('@/auth/provider', () => import('@/auth/provider.stub'))

type State = {
  threads?: Schema['ThreadOut'][]
  /** Messages by thread id. */
  messages?: Record<string, Schema['MessageOut'][]>
  documents?: Schema['DocumentOut'][]
  sources?: Schema['SourceOut'][]
}

const page = (items: unknown[], next_cursor: string | null = null) => json({ items, next_cursor })

function setup(path: string, state: State = {}, routes: Routes = {}) {
  const data = {
    threads: state.threads ?? [thread(), thread({ id: 't2', title: 'Redirects' })],
    messages: state.messages ?? {},
    documents: state.documents ?? [doc()],
    sources: state.sources ?? [],
  }
  const stream = fakeStream()
  const get = (id: string) => () => page(data.messages[id] ?? [])
  const api = fakeApi({
    'GET /api/projects': () => json([project(), project({ id: 'p2', name: 'Handbook' })]),
    'GET /api/projects/p1': () => json(project()),
    'GET /api/projects/p2': () => json(project({ id: 'p2', name: 'Handbook' })),
    'GET /api/projects/p1/sources': () => json(data.sources),
    'GET /api/projects/p1/documents': () => json(data.documents),
    'GET /api/projects/p1/threads': () => page(data.threads),
    'GET /api/threads/t1/messages': get('t1'),
    'GET /api/threads/t2/messages': get('t2'),
    'GET /api/threads/t9/messages': get('t9'),
    'POST /api/projects/p1/threads': () => {
      const created = thread({ id: 't9', title: 'New chat' })
      data.threads = [created, ...data.threads]
      return json(created, 201)
    },
    'POST /api/threads/t1/messages': stream.respond,
    'POST /api/threads/t9/messages': stream.respond,
    'GET /api/chunks/c1': () => json(chunk(1)),
    'GET /api/chunks/c2': () => json(chunk(2)),
    'GET /api/messages/a1/trace': () => json(trace()),
    ...routes,
  })
  const view = renderRoute(path)
  return { ...view, api, data, stream, user: userEvent.setup() }
}

const box = () => screen.findByRole<HTMLTextAreaElement>('textbox', { name: 'Your question' })
const sendButton = () => screen.getByRole('button', { name: 'Send' })
const evidence = () => screen.getByRole('region', { name: 'Evidence' })
const liveRegions = () => [...window.document.querySelectorAll<HTMLElement>('[aria-live="polite"]')]

async function ask(user: ReturnType<typeof userEvent.setup>, question: string) {
  await user.type(await box(), `${question}{Enter}`)
}

const retrieval = (thread_id = 't1', count = 2) => ({
  thread_id,
  user_message_id: 'u5',
  message_id: 'a5',
  query: 'standalone',
  passages: Array.from({ length: count }, (_, i) => passage(i + 1)),
})
const finalAnswer = {
  content: 'A 204 response cannot contain content.[1]',
  citations: [citation(1)],
}
const done = { message_id: 'a5', grounded: true, refused: false }
const stored = (thread_id = 't1') => [
  userMessage('u5', 'What is a 204?', { thread_id }),
  answerMessage('a5', finalAnswer.content, {
    thread_id,
    grounded: true,
    citations: finalAnswer.citations,
  }),
]

describe('Workspace: sending', () => {
  it('creates the thread on the first question, moves to it and streams the answer', async () => {
    const { api, stream, user, router } = setup('/app/p/p1')
    await ask(user, 'What is a 204?')

    // The question appears at once.
    expect(await screen.findByRole('heading', { name: 'What is a 204?' })).toBeInTheDocument()
    await waitFor(() => expect(router.state.location.pathname).toBe('/app/p/p1/t/t9'))
    expect(api.made('POST /api/projects/p1/threads')).toHaveLength(1)
    await waitFor(() => expect(api.made('POST /api/threads/t9/messages')).toHaveLength(1))
    expect(api.made('POST /api/threads/t9/messages')[0].body).toEqual({
      content: 'What is a 204?',
    })
    // The move to the new thread did not stop the stream.
    expect(stream.signal?.aborted).toBe(false)

    await stream.send('retrieval', retrieval('t9', 5))
    expect(screen.getByText('Found 5 passages')).toBeInTheDocument()
    for (const n of [1, 2, 3, 4, 5]) expect(screen.getByText(`Section ${n}`)).toBeInTheDocument()
    expect(await box()).toHaveValue('')

    await stream.send('token', { text: 'A 204 response ' })
    await stream.send('token', { text: 'cannot.' })
    expect(screen.getByText('A 204 response cannot.')).toBeInTheDocument()
  })

  it('shows the finished answer once, after reading the history again', async () => {
    const { api, data, stream, user } = setup('/app/p/p1/t/t1')
    await ask(user, 'What is a 204?')
    await stream.send('retrieval', retrieval())
    await stream.send('citations', finalAnswer)
    const reads = api.made('GET /api/threads/t1/messages').length
    data.messages.t1 = stored()
    await stream.send('done', done)
    await stream.close()

    await waitFor(() =>
      expect(api.made('GET /api/threads/t1/messages').length).toBeGreaterThan(reads),
    )
    // Feedback is offered for stored answers only, so this is the history's copy.
    expect(await screen.findByRole('group', { name: 'Helpful?' })).toBeInTheDocument()
    expect(screen.getAllByRole('heading', { name: 'What is a 204?' })).toHaveLength(1)
    expect(screen.getAllByRole('list', { name: 'Exhibits cited' })).toHaveLength(1)
    expect(liveRegions()).toHaveLength(1)
  })

  it('keeps one live region through the answer, busy until it ends', async () => {
    const { data, stream, user } = setup('/app/p/p1/t/t1')
    await ask(user, 'What is a 204?')
    await stream.send('retrieval', retrieval())
    const [region] = liveRegions()
    expect(region).toHaveAttribute('aria-busy', 'true')
    await stream.send('citations', finalAnswer)
    data.messages.t1 = stored()
    await stream.send('done', done)
    await stream.close()
    await screen.findByRole('group', { name: 'Helpful?' })
    expect(liveRegions()).toEqual([region])
    expect(region).toHaveAttribute('aria-busy', 'false')
  })

  it('disables Send while a reply runs', async () => {
    const { data, stream, user, api } = setup('/app/p/p1/t/t1')
    await ask(user, 'What is a 204?')
    await stream.send('retrieval', retrieval())
    await user.type(await box(), 'next?{Enter}')
    expect(sendButton()).toBeDisabled()
    expect(api.made('POST /api/threads/t1/messages')).toHaveLength(1)

    data.messages.t1 = stored()
    await stream.send('citations', finalAnswer)
    await stream.send('done', done)
    await stream.close()
    await waitFor(() => expect(sendButton()).toBeEnabled())
    expect(await box()).toHaveValue('next?')
  })

  it('takes exhibits of a live answer from the stream, not from the API', async () => {
    const { api, stream, user } = setup('/app/p/p1/t/t1')
    await ask(user, 'What is a 204?')
    await stream.send('retrieval', retrieval())
    await stream.send('citations', finalAnswer)

    await user.click(screen.getByRole('button', { name: 'Exhibit 1' }))
    expect(within(evidence()).getByRole('tabpanel')).toHaveTextContent('Passage 1 text.')
    expect(api.made('GET /api/chunks/c1')).toHaveLength(0)
  })

  it('keeps the text and offers to ask again when the answer fails', async () => {
    const { api, stream, user } = setup('/app/p/p1/t/t1')
    await ask(user, 'What is a 204?')
    await stream.send('retrieval', retrieval())
    await stream.send('token', { text: 'A 204 resp' })
    await stream.send('error', {
      code: 'llm_timeout',
      message: 'The AI model timed out.',
      message_id: null,
    })
    await stream.close()
    expect(screen.getByText('A 204 resp')).toBeInTheDocument()
    expect(screen.getByText('The AI model timed out.')).toBeInTheDocument()

    await user.click(screen.getByRole('button', { name: 'Ask again' }))
    await waitFor(() => expect(api.made('POST /api/threads/t1/messages')).toHaveLength(2))
    expect(api.made('POST /api/threads/t1/messages')[1].body).toEqual({
      content: 'What is a 204?',
    })
  })

  it('says so when the connection ends before the answer does', async () => {
    const { stream, user } = setup('/app/p/p1/t/t1')
    await ask(user, 'What is a 204?')
    await stream.send('retrieval', retrieval())
    await stream.send('token', { text: 'Half an ans' })
    await stream.close()
    expect(
      await screen.findByText('The connection ended before the answer finished.'),
    ).toBeInTheDocument()
    expect(screen.getByText('Half an ans')).toBeInTheDocument()
    expect(sendButton()).toBeDisabled() // only because the box is empty
    await user.type(await box(), 'x')
    expect(sendButton()).toBeEnabled()
  })

  it.each([
    [429, 'rate limit exceeded', 'Too many requests', 'Wait 30 seconds, then try again.'],
    [
      409,
      'a reply is already being written in this thread',
      "That can't be done right now",
      'a reply is already being written in this thread',
    ],
    [401, 'not signed in', 'Your session ended', 'Sign in again to continue.'],
  ])('leaves the question in the box after a %s', async (status, detail, title, text) => {
    const { user } = setup(
      '/app/p/p1/t/t1',
      {},
      {
        'POST /api/threads/t1/messages': () => json({ detail }, status, { 'Retry-After': '30' }),
      },
    )
    await ask(user, 'What is a 204?')
    const alert = await screen.findByText(title)
    expect(alert.closest('[role="alert"]')).toHaveTextContent(text)
    expect(await box()).toHaveValue('What is a 204?')
    expect(screen.queryByRole('heading', { name: 'What is a 204?' })).not.toBeInTheDocument()
    expect(sendButton()).toBeEnabled()
    const link = screen.queryByRole('link', { name: 'Sign in again' })
    if (status === 401) {
      expect(link).toHaveAttribute('href', '/sign-in')
      expect(link?.closest('[role="alert"]')).not.toBeNull()
    } else expect(link).not.toBeInTheDocument()
  })

  it('keeps the question when the new thread is refused its first answer', async () => {
    const { user, router, api } = setup(
      '/app/p/p1',
      {},
      {
        'POST /api/threads/t9/messages': () => json({ detail: 'rate limit exceeded' }, 429),
      },
    )
    await ask(user, 'What is a 204?')
    expect(await screen.findByText('Too many requests')).toBeInTheDocument()
    await waitFor(() => expect(router.state.location.pathname).toBe('/app/p/p1/t/t9'))
    expect(screen.getByText('Too many requests')).toBeInTheDocument()
    expect(await box()).toHaveValue('What is a 204?')
    // The next try goes to the thread that now exists.
    await user.click(sendButton())
    await waitFor(() => expect(api.made('POST /api/threads/t9/messages')).toHaveLength(2))
    expect(api.made('POST /api/projects/p1/threads')).toHaveLength(1)
  })

  it('stops the stream on a switch of thread and shows none of it there', async () => {
    const { stream, user, router } = setup('/app/p/p1/t/t1', {
      messages: {
        t2: [userMessage('u2', 'About redirects?'), answerMessage('a2', 'They move.')],
      },
    })
    await ask(user, 'What is a 204?')
    await stream.send('retrieval', retrieval())
    await stream.send('token', { text: 'Secret partial text' })

    await user.click(await screen.findByRole('link', { name: 'Redirects' }))
    expect(await screen.findByText('They move.')).toBeInTheDocument()
    expect(router.state.location.pathname).toBe('/app/p/p1/t/t2')
    expect(stream.signal?.aborted).toBe(true)
    expect(screen.queryByText(/Secret partial text/)).not.toBeInTheDocument()
    expect(screen.queryByRole('heading', { name: 'What is a 204?' })).not.toBeInTheDocument()
    expect(
      screen
        .queryAllByRole('alert')
        .map((a) => a.textContent)
        .join(''),
    ).toBe('')
    await user.type(await box(), 'x')
    expect(sendButton()).toBeEnabled()
  })

  it('has taken the question once the response is open, before anything is retrieved', async () => {
    const { stream, user } = setup('/app/p/p1/t/t1', {
      messages: { t2: [userMessage('u2', 'About redirects?'), answerMessage('a2', 'They move.')] },
    })
    await ask(user, 'What is a 204?')
    // No event yet: retrieval is still running.
    expect(await screen.findByRole('heading', { name: 'What is a 204?' })).toBeInTheDocument()
    await waitFor(async () => expect(await box()).toHaveValue(''))

    await user.click(screen.getByRole('link', { name: 'Redirects' }))
    expect(await screen.findByText('They move.')).toBeInTheDocument()
    expect(stream.signal?.aborted).toBe(true)
    expect(await box()).toHaveValue('')
    expect(sendButton()).toBeDisabled()
  })

  it('keeps a typed draft to its own thread', async () => {
    const { user, router } = setup('/app/p/p1/t/t1')
    await user.type(await box(), 'half a thought')
    await user.click(await screen.findByRole('link', { name: 'Redirects' }))
    await waitFor(() => expect(router.state.location.pathname).toBe('/app/p/p1/t/t2'))
    await waitFor(async () => expect(await box()).toHaveValue(''))
  })

  it('shows a turn dropped before retrieval only once', async () => {
    const { data, stream, user, api } = setup('/app/p/p1/t/t1', { messages: { t1: exchange(1) } })
    await screen.findByRole('heading', { name: 'Question 1?' })
    await ask(user, 'What is a 204?')
    await waitFor(() => expect(api.made('POST /api/threads/t1/messages')).toHaveLength(1))
    const later = { created_at: '2026-11-30T10:00:00Z' }
    data.messages.t1 = [
      ...exchange(1),
      userMessage('u5', 'What is a 204?', later),
      answerMessage('a5', '', { ...later, status: 'incomplete' }),
    ]
    await stream.close()
    expect(await screen.findByText('Stopped before finishing')).toBeInTheDocument()
    expect(screen.getAllByRole('heading', { name: 'What is a 204?' })).toHaveLength(1)
    expect(
      screen.queryByText('The connection ended before the answer finished.'),
    ).not.toBeInTheDocument()
  })

  it('keeps the previous answer on screen when asking again before it is read back', async () => {
    const first = fakeStream()
    const second = fakeStream()
    const streams = [first, second]
    let reads = 0
    const { user } = setup(
      '/app/p/p1/t/t1',
      {},
      {
        'POST /api/threads/t1/messages': (call) => streams.shift()!.respond(call),
        // The history is read once; every later read is still on its way.
        'GET /api/threads/t1/messages': () =>
          reads++ === 0 ? page([]) : new Promise<Response>(() => {}),
      },
    )
    await screen.findByRole('heading', { name: 'Ask about these documents' })
    await ask(user, 'What is a 204?')
    await first.send('retrieval', retrieval())
    await first.send('citations', finalAnswer)
    await first.send('done', done)
    await first.close()

    await ask(user, 'And a 304?')
    await second.send('retrieval', {
      ...retrieval(),
      user_message_id: 'u6',
      message_id: 'a6',
    })
    const questions = screen.getAllByRole('heading', { level: 2, name: /\?$/ })
    expect(questions.map((h) => h.textContent)).toEqual(['What is a 204?', 'And a 304?'])
    expect(screen.getByRole('list', { name: 'Exhibits cited' })).toBeInTheDocument()
  })

  it('does not bring a stored turn back once it leaves the loaded history', async () => {
    const streams = [fakeStream(), fakeStream()]
    const [first, second] = streams
    const { data, user } = setup(
      '/app/p/p1/t/t1',
      {},
      { 'POST /api/threads/t1/messages': (call) => streams.shift()!.respond(call) },
    )
    const questions = () =>
      screen.getAllByRole('heading', { level: 2, name: /\?$/ }).map((h) => h.textContent)
    await screen.findByRole('heading', { name: 'Ask about these documents' })
    await ask(user, 'What is a 204?')
    await first.send('retrieval', retrieval())
    await first.send('citations', finalAnswer)
    data.messages.t1 = stored()
    await first.send('done', done)
    await first.close()
    await screen.findByRole('group', { name: 'Helpful?' })

    await ask(user, 'And a 304?')
    await second.send('retrieval', { ...retrieval(), user_message_id: 'u6', message_id: 'a6' })
    await second.send('citations', finalAnswer)
    // The newest page no longer reaches back to the first exchange.
    data.messages.t1 = [
      userMessage('u6', 'And a 304?'),
      answerMessage('a6', finalAnswer.content, { grounded: true, citations: [citation(1)] }),
    ]
    await second.send('done', { ...done, message_id: 'a6' })
    await second.close()
    await waitFor(() => expect(questions()).toEqual(['And a 304?']))
  })

  it('stays on the thread chosen while the new one was still being made', async () => {
    let create!: (response: Response) => void
    const { user, router, api } = setup(
      '/app/p/p1',
      {},
      { 'POST /api/projects/p1/threads': () => new Promise<Response>((r) => (create = r)) },
    )
    await ask(user, 'What is a 204?')
    await user.click(await screen.findByRole('link', { name: 'Redirects' }))
    await act(async () => {
      create(json(thread({ id: 't9' }), 201))
      await new Promise((resolve) => setTimeout(resolve, 0))
    })
    expect(router.state.location.pathname).toBe('/app/p/p1/t/t2')
    expect(api.made('POST /api/threads/t9/messages')).toHaveLength(0)
    expect(await box()).toHaveValue('')
    expect(screen.queryByRole('heading', { name: 'What is a 204?' })).not.toBeInTheDocument()
  })

  // The router has moved but React has not rendered it yet, so no effect has run: `act`
  // holds the render back until its callback ends.
  it('does not pull the reader back to a new thread made just after they left', async () => {
    let create!: (response: Response) => void
    const { user, router, api } = setup(
      '/app/p/p1',
      {},
      { 'POST /api/projects/p1/threads': () => new Promise<Response>((r) => (create = r)) },
    )
    await ask(user, 'What is a 204?')
    await waitFor(() => expect(api.made('POST /api/projects/p1/threads')).toHaveLength(1))
    await act(async () => {
      await router.navigate('/app/p/p1/t/t2')
      create(json(thread({ id: 't9' }), 201))
      await new Promise((resolve) => setTimeout(resolve, 20))
    })
    expect(router.state.location.pathname).toBe('/app/p/p1/t/t2')
    expect(api.made('POST /api/threads/t9/messages')).toHaveLength(0)
    expect(await box()).toHaveValue('')
  })

  it('stops the stream when the page is left', async () => {
    const { stream, user, router } = setup('/app/p/p1/t/t1')
    await ask(user, 'What is a 204?')
    await stream.send('retrieval', retrieval())
    await act(() => router.navigate('/app/p/p2'))
    await waitFor(() => expect(stream.signal?.aborted).toBe(true))
  })

  it('does not scroll down for new text once the reader has scrolled up', async () => {
    const { stream, user } = setup('/app/p/p1/t/t1')
    await ask(user, 'What is a 204?')
    await stream.send('retrieval', retrieval())

    const scroller = screen.getByTestId('thread-scroll')
    let top = 0
    Object.defineProperties(scroller, {
      scrollHeight: { configurable: true, get: () => 1000 },
      clientHeight: { configurable: true, get: () => 400 },
      scrollTop: {
        configurable: true,
        get: () => top,
        set: (value: number) => (top = value),
      },
    })
    await stream.send('token', { text: 'one ' })
    expect(top).toBe(1000) // follows while at the bottom

    top = 100
    act(() => void scroller.dispatchEvent(new Event('scroll')))
    await stream.send('token', { text: 'two ' })
    expect(top).toBe(100)

    top = 600
    act(() => void scroller.dispatchEvent(new Event('scroll')))
    await stream.send('token', { text: 'three' })
    expect(top).toBe(1000)
  })
})

describe('Workspace: history and exhibits', () => {
  const history = { messages: { t1: exchange(1) } }

  it('shows the thread, with the latest answer’s first exhibit open', async () => {
    setup('/app/p/p1/t/t1', history)
    expect(
      await screen.findByRole('heading', { level: 1, name: 'Message bodies' }),
    ).toBeInTheDocument()
    expect(await screen.findByRole('heading', { name: 'Question 1?' })).toBeInTheDocument()
    expect(await within(evidence()).findByRole('tabpanel')).toBeInTheDocument()
    await waitFor(() =>
      expect(within(evidence()).getByRole('tabpanel')).toHaveTextContent('Stored passage 1.'),
    )
    expect(screen.getByRole('button', { name: 'Exhibit 1' })).toHaveAttribute(
      'aria-pressed',
      'true',
    )
  })

  it('fetches the passage of a marker that is opened', async () => {
    const { api, user } = setup('/app/p/p1/t/t1', history)
    await user.click(await screen.findByRole('button', { name: 'Exhibit 2' }))
    await waitFor(() =>
      expect(within(evidence()).getByRole('tabpanel')).toHaveTextContent('Stored passage 2.'),
    )
    expect(api.made('GET /api/chunks/c2')).toHaveLength(1)
    expect(within(evidence()).getByRole('tab', { name: 'Exhibit 2' })).toHaveAttribute(
      'aria-selected',
      'true',
    )
  })

  it('keeps the open exhibit when a question is refused, and follows the next answer', async () => {
    let refuse = true
    const stream = fakeStream()
    const { user } = setup('/app/p/p1/t/t1', history, {
      'POST /api/threads/t1/messages': (call) =>
        refuse ? json({ detail: 'rate limit exceeded' }, 429) : stream.respond(call),
    })
    const tab = (n: number) => within(evidence()).getByRole('tab', { name: `Exhibit ${n}` })
    await user.click(await screen.findByRole('button', { name: 'Exhibit 2' }))
    await ask(user, 'More?')
    await screen.findByText('Too many requests')
    expect(tab(2)).toHaveAttribute('aria-selected', 'true')

    refuse = false
    await user.click(sendButton())
    await stream.send('retrieval', retrieval())
    expect(evidence()).toHaveTextContent('Exhibits appear when the answer is finished.')
    await stream.send('citations', finalAnswer)
    expect(tab(1)).toHaveAttribute('aria-selected', 'true')
    expect(within(evidence()).getByRole('tabpanel')).toHaveTextContent('Passage 1 text.')
  })

  it('says the source was removed when the passage is gone', async () => {
    setup('/app/p/p1/t/t1', history, {
      'GET /api/chunks/c1': () => json({ detail: 'passage not found' }, 404),
    })
    expect(await screen.findByText('This source has since been removed')).toBeInTheDocument()
  })

  it('names any other failure to read the passage, and retries', async () => {
    let fail = true
    const { user } = setup('/app/p/p1/t/t1', history, {
      'GET /api/chunks/c1': () => (fail ? json({ detail: 'slow down' }, 429) : json(chunk(1))),
    })
    expect(await screen.findByText('Too many requests')).toBeInTheDocument()
    // The numbers stay, so another passage can still be opened.
    await user.click(within(evidence()).getByRole('tab', { name: 'Exhibit 2' }))
    await waitFor(() =>
      expect(within(evidence()).getByRole('tabpanel')).toHaveTextContent('Stored passage 2.'),
    )
    await user.click(within(evidence()).getByRole('tab', { name: 'Exhibit 1' }))
    expect(await screen.findByText('Too many requests')).toBeInTheDocument()
    fail = false
    await user.click(screen.getByRole('button', { name: 'Try again' }))
    await waitFor(() =>
      expect(within(evidence()).getByRole('tabpanel')).toHaveTextContent('Stored passage 1.'),
    )
  })

  it.each([
    ['refused', answerMessage('a1', NOT_FOUND), "No exhibit: the documents don't contain this"],
    ['uncited', answerMessage('a1', 'Trust me.'), 'No passage was cited'],
    [
      'error',
      answerMessage('a1', 'Half', {
        status: 'error',
        error: { code: 'llm_error', message: 'The model failed.' },
      }),
      'The model failed.',
    ],
    [
      'incomplete',
      answerMessage('a1', 'Half', { status: 'incomplete' }),
      'Stopped before finishing',
    ],
  ])('shows a stored %s answer as such', async (_state, message, text) => {
    setup('/app/p/p1/t/t1', {
      messages: { t1: [userMessage('u1', 'Q?'), message] },
    })
    expect(await screen.findByText(text)).toBeInTheDocument()
  })

  it('asks a failed stored question again', async () => {
    const { api, user } = setup('/app/p/p1/t/t1', {
      messages: {
        t1: [userMessage('u1', 'Q?'), answerMessage('a1', '', { status: 'incomplete' })],
      },
    })
    await user.click(await screen.findByRole('button', { name: 'Ask again' }))
    await waitFor(() => expect(api.made('POST /api/threads/t1/messages')).toHaveLength(1))
    expect(api.made('POST /api/threads/t1/messages')[0].body).toEqual({
      content: 'Q?',
    })
    // The button goes away, so focus is put somewhere useful.
    expect(await box()).toHaveFocus()
  })

  it('loads earlier messages with the cursor', async () => {
    const { user, api } = setup(
      '/app/p/p1/t/t1',
      {},
      {
        'GET /api/threads/t1/messages': (call) =>
          new URL(call.request.url).searchParams.get('cursor') === 'older'
            ? page(exchange(1))
            : page(exchange(2), 'older'),
      },
    )
    await user.click(await screen.findByRole('button', { name: 'Load earlier' }))
    expect(await screen.findByRole('heading', { name: 'Question 1?' })).toBeInTheDocument()
    const headings = screen.getAllByRole('heading', { name: /^Question/ })
    expect(headings.map((h) => h.textContent)).toEqual(['Question 1?', 'Question 2?'])
    expect(api.made('GET /api/threads/t1/messages')).toHaveLength(2)
    expect(screen.queryByRole('button', { name: 'Load earlier' })).not.toBeInTheDocument()
  })

  it('says so when the thread does not exist', async () => {
    setup(
      '/app/p/p1/t/t1',
      {},
      {
        'GET /api/threads/t1/messages': () => json({ detail: 'thread not found' }, 404),
      },
    )
    expect(await screen.findByText('thread not found')).toBeInTheDocument()
    expect(screen.getByRole('link', { name: 'Start a new thread' })).toHaveAttribute(
      'href',
      '/app/p/p1',
    )
    expect(screen.queryByRole('textbox', { name: 'Your question' })).not.toBeInTheDocument()
  })

  it('says so when the project does not exist', async () => {
    const missing = () => json({ detail: 'project not found' }, 404)
    setup(
      '/app/p/p1',
      {},
      {
        'GET /api/projects/p1': missing,
        'GET /api/projects/p1/documents': missing,
        'GET /api/projects/p1/sources': missing,
        'GET /api/projects/p1/threads': missing,
      },
    )
    // Waited for first: the thread list can show its own 404 before the page is replaced.
    expect(await screen.findByRole('link', { name: 'Back to projects' })).toHaveAttribute(
      'href',
      '/app',
    )
    expect(screen.getByText('project not found')).toBeInTheDocument()
    expect(screen.queryByRole('textbox', { name: 'Your question' })).not.toBeInTheDocument()
  })

  it('points to Sources while no document is ready', async () => {
    setup('/app/p/p1', { documents: [doc({ status: 'failed', chunk_count: 0 })] })
    expect(await screen.findByRole('heading', { name: 'No documents ready yet' })).toBeVisible()
    expect(screen.getByRole('link', { name: 'Go to sources' })).toHaveAttribute(
      'href',
      '/app/p/p1/sources',
    )
  })

  it('counts a document being re-synced, whose active version still answers', async () => {
    setup('/app/p/p1', { documents: [doc({ status: 'queued', chunk_count: 12 })] })
    expect(await screen.findByRole('heading', { name: 'Ask about these documents' })).toBeVisible()
  })

  it('does not count a document being deleted', async () => {
    setup('/app/p/p1', { documents: [doc({ status: 'deleting', chunk_count: 12 })] })
    expect(await screen.findByRole('heading', { name: 'No documents ready yet' })).toBeVisible()
  })

  it('invites a question once a document is ready', async () => {
    setup('/app/p/p1')
    expect(await screen.findByRole('heading', { name: 'Ask about these documents' })).toBeVisible()
    expect(screen.queryByRole('link', { name: 'Go to sources' })).not.toBeInTheDocument()
  })
})

describe('Workspace: rail and threads', () => {
  it('names a web page source by the end of its address, with the whole of it on hover', async () => {
    setup('/app/p/p1', { sources: [source()] })
    const list = await screen.findByRole('list', { name: 'Sources' })
    expect(await within(list).findByText('guide')).toHaveAttribute(
      'title',
      'https://example.com/guide',
    )
  })

  it('lists sources and uploads with their state, and links to Sources', async () => {
    setup('/app/p/p1', {
      sources: [source({ sync: { status: 'running' } })],
      documents: [
        doc({ status: 'embedding', progress: { done: 14, total: 22 } }),
        doc({ id: 'd2', source_id: 's1', filename: 'from-source.md' }),
      ],
    })
    const list = await screen.findByRole('list', { name: 'Sources' })
    await waitFor(() => expect(list).toHaveTextContent('guide'))
    expect(list).toHaveTextContent('Syncing')
    await waitFor(() => expect(list).toHaveTextContent('handbook.md'))
    expect(list).toHaveTextContent('Embedding 14 of 22')
    // A document of a source is covered by its source's row.
    expect(list).not.toHaveTextContent('from-source.md')
    expect(screen.getByRole('link', { name: 'Add a source' })).toHaveAttribute(
      'href',
      '/app/p/p1/sources',
    )
  })

  it('switches project', async () => {
    const { user, router } = setup('/app/p/p1')
    await screen.findByRole('option', { name: 'Handbook' })
    await user.selectOptions(screen.getByRole('combobox', { name: 'Project' }), 'p2')
    await waitFor(() => expect(router.state.location.pathname).toBe('/app/p/p2'))
  })

  it('marks the open thread and starts a new one', async () => {
    const { user, router } = setup('/app/p/p1/t/t1')
    expect(await screen.findByRole('link', { name: 'Message bodies' })).toHaveAttribute(
      'aria-current',
      'page',
    )
    await user.click(screen.getByRole('link', { name: 'New thread' }))
    await waitFor(() => expect(router.state.location.pathname).toBe('/app/p/p1'))
    expect(await screen.findByRole('heading', { level: 1, name: 'New thread' })).toBeInTheDocument()
  })

  it('loads older threads', async () => {
    const { user } = setup(
      '/app/p/p1',
      {},
      {
        'GET /api/projects/p1/threads': (call) =>
          new URL(call.request.url).searchParams.get('cursor') === 'more'
            ? page([thread({ id: 't3', title: 'Ancient' })])
            : page([thread()], 'more'),
      },
    )
    await user.click(await screen.findByRole('button', { name: 'Load older threads' }))
    expect(await screen.findByRole('link', { name: 'Ancient' })).toBeInTheDocument()
  })

  it('says so when older threads cannot be loaded', async () => {
    const { user } = setup(
      '/app/p/p1',
      {},
      {
        'GET /api/projects/p1/threads': (call) =>
          new URL(call.request.url).searchParams.has('cursor')
            ? json({ detail: 'rate limit exceeded' }, 429)
            : page([thread()], 'more'),
      },
    )
    await user.click(await screen.findByRole('button', { name: 'Load older threads' }))
    expect(await screen.findByText("Couldn't load older threads.")).toBeInTheDocument()
    expect(screen.getByRole('link', { name: 'Message bodies' })).toBeInTheDocument()
  })

  it('renames a thread, and Escape leaves it as it was', async () => {
    const { user, api, data } = setup(
      '/app/p/p1',
      {},
      {
        'PATCH /api/threads/t1': (call) => {
          const { title } = call.body as { title: string }
          data.threads = [thread({ title }), data.threads[1]]
          return json(data.threads[0])
        },
      },
    )
    await user.click(await screen.findByRole('button', { name: 'Rename Message bodies' }))
    const input = screen.getByRole('textbox', { name: 'Thread name' })
    expect(input).toHaveFocus()
    expect(input).toHaveAttribute('maxlength', '100')
    await user.type(input, ' changed{Escape}')
    expect(screen.getByRole('button', { name: 'Rename Message bodies' })).toHaveFocus()
    expect(api.made('PATCH /api/threads/t1')).toHaveLength(0)

    await user.click(screen.getByRole('button', { name: 'Rename Message bodies' }))
    await user.clear(screen.getByRole('textbox', { name: 'Thread name' }))
    await user.type(screen.getByRole('textbox', { name: 'Thread name' }), '  Bodies {Enter}')
    expect(await screen.findByRole('link', { name: 'Bodies' })).toBeInTheDocument()
    expect(api.made('PATCH /api/threads/t1')[0].body).toEqual({
      title: 'Bodies',
    })
    await waitFor(() => expect(screen.getByRole('button', { name: 'Rename Bodies' })).toHaveFocus())
  })

  it('deletes a thread only after a yes, and leaves it if it was open', async () => {
    const { user, api, router, data } = setup(
      '/app/p/p1/t/t1',
      {},
      {
        'DELETE /api/threads/t1': () => {
          data.threads = [data.threads[1]]
          return new Response(null, { status: 204 })
        },
      },
    )
    await user.click(await screen.findByRole('button', { name: 'Delete Message bodies' }))
    const dialog = screen.getByRole('dialog', {
      name: 'Delete Message bodies?',
    })
    await user.click(within(dialog).getByRole('button', { name: 'Cancel' }))
    expect(api.made('DELETE /api/threads/t1')).toHaveLength(0)

    await user.click(screen.getByRole('button', { name: 'Delete Message bodies' }))
    await user.click(screen.getByRole('button', { name: 'Delete thread' }))
    await waitFor(() => expect(router.state.location.pathname).toBe('/app/p/p1'))
    expect(screen.queryByRole('link', { name: 'Message bodies' })).not.toBeInTheDocument()
    expect(screen.queryByRole('dialog')).not.toBeInTheDocument()
  })

  it('shows why a thread could not be deleted', async () => {
    const detail = 'a reply is already being written in this thread'
    const { user } = setup(
      '/app/p/p1',
      {},
      {
        'DELETE /api/threads/t1': () => json({ detail }, 409),
      },
    )
    await user.click(await screen.findByRole('button', { name: 'Delete Message bodies' }))
    await user.click(screen.getByRole('button', { name: 'Delete thread' }))
    const dialog = screen.getByRole('dialog')
    expect(await within(dialog).findByText(detail)).toBeInTheDocument()
    expect(screen.getByRole('link', { name: 'Message bodies' })).toBeInTheDocument()
  })
})

describe('Workspace: feedback', () => {
  const history = { messages: { t1: exchange(1) } }
  const route = 'PUT /api/messages/a1/feedback'
  const feedbackRoutes = (): Routes => ({
    [route]: (call) => json({ ...(call.body as object), at: '2026-11-20T10:00:00Z' }),
    'DELETE /api/messages/a1/feedback': () => new Response(null, { status: 204 }),
  })
  const helpful = () => screen.findByRole('group', { name: 'Helpful?' })
  const button = (group: HTMLElement, name: string) => within(group).getByRole('button', { name })

  it('rates yes and takes it back', async () => {
    const { user, api } = setup('/app/p/p1/t/t1', history, feedbackRoutes())
    const group = await helpful()
    expect(button(group, 'Yes')).toHaveAttribute('aria-pressed', 'false')
    await user.click(button(group, 'Yes'))
    await waitFor(() => expect(button(group, 'Yes')).toHaveAttribute('aria-pressed', 'true'))
    expect(api.made(route)[0].body).toEqual({ rating: 'up' })
    await user.click(button(group, 'Yes'))
    await waitFor(() => expect(button(group, 'Yes')).toHaveAttribute('aria-pressed', 'false'))
    expect(api.made('DELETE /api/messages/a1/feedback')).toHaveLength(1)
  })

  it('opens an optional comment on no', async () => {
    const { user, api } = setup('/app/p/p1/t/t1', history, feedbackRoutes())
    const group = await helpful()
    await user.click(button(group, 'No'))
    await waitFor(() => expect(button(group, 'No')).toHaveAttribute('aria-pressed', 'true'))
    expect(api.made(route)[0].body).toEqual({ rating: 'down' })
    const comment = screen.getByRole('textbox', {
      name: 'What was wrong? (optional)',
    })
    expect(comment).toHaveAttribute('maxlength', '1000')
    await user.type(comment, 'Wrong section')
    await user.click(screen.getByRole('button', { name: 'Save comment' }))
    expect(await screen.findByText('Comment saved')).toBeInTheDocument()
    expect(api.made(route)[1].body).toEqual({
      rating: 'down',
      comment: 'Wrong section',
    })
    expect(screen.queryByRole('textbox', { name: /What was wrong/ })).not.toBeInTheDocument()
    // The saved comment can be edited.
    await user.click(screen.getByRole('button', { name: 'Edit comment' }))
    expect(screen.getByRole('textbox', { name: /What was wrong/ })).toHaveValue('Wrong section')
  })

  it('shows a stored rating and a failed change', async () => {
    const [question, answer] = exchange(1)
    const { user } = setup(
      '/app/p/p1/t/t1',
      {
        messages: {
          t1: [
            question,
            {
              ...answer,
              feedback: { rating: 'up', at: '2026-11-20T10:00:00Z' },
            },
          ],
        },
      },
      { [route]: () => json({ detail: 'rate limit exceeded' }, 429) },
    )
    const group = await helpful()
    expect(button(group, 'Yes')).toHaveAttribute('aria-pressed', 'true')
    await user.click(button(group, 'No'))
    expect(await screen.findByText('Too many requests')).toBeInTheDocument()
    expect(button(group, 'Yes')).toHaveAttribute('aria-pressed', 'true')
    expect(button(group, 'No')).toHaveAttribute('aria-pressed', 'false')
  })

  it('is not offered for an answer that failed', async () => {
    setup('/app/p/p1/t/t1', {
      messages: {
        t1: [userMessage('u1', 'Q?'), answerMessage('a1', '', { status: 'incomplete' })],
      },
    })
    expect(await screen.findByText('Stopped before finishing')).toBeInTheDocument()
    expect(screen.queryByRole('group', { name: 'Helpful?' })).not.toBeInTheDocument()
  })
})

const TRACE = 'GET /api/messages/a1/trace'
const traceHeading = () => screen.queryByRole('heading', { name: 'How this answer was found' })
// Each answer's own control, named after its question.
const howButtons = () => screen.queryAllByRole('button', { name: /^How this was found/ })
const how = (question: string) =>
  screen.findByRole('button', { name: `How this was found: ${question}` })
const tracePanel = (question: string) =>
  screen.getByRole('region', { name: `How this answer was found ${question}` })
const history = () => ({ messages: { t1: exchange(1) } })

describe('Workspace: how an answer was found, on a wide screen', () => {
  it('shows the latest answer’s trace under the sheet', async () => {
    const { api } = setup('/app/p/p1/t/t1', history())
    expect(await screen.findByText('Which status codes forbid a body?')).toBeInTheDocument()
    expect(traceHeading()).toBeInTheDocument()
    expect(api.made(TRACE)).toHaveLength(1)
    expect(tracePanel('Question 1?')).toBeInTheDocument()
    expect(howButtons()).toHaveLength(1)
    expect(howButtons()[0]).toHaveAttribute('aria-current', 'true')
  })

  it('names the cited candidates by their exhibit', async () => {
    setup('/app/p/p1/t/t1', history())
    const table = await screen.findByRole('table')
    expect(within(table).getByText('Exhibit 1')).toBeInTheDocument()
    expect(within(table).getByText('Exhibit 2')).toBeInTheDocument()
    expect(within(table).queryByText('used')).not.toBeInTheDocument()
  })

  it('shows the trace of a refusal, which has no exhibit', async () => {
    const [question, answer] = exchange(1)
    setup('/app/p/p1/t/t1', {
      messages: { t1: [question, { ...answer, content: NOT_FOUND, citations: [] }] },
    })
    expect(await screen.findByText('Which status codes forbid a body?')).toBeInTheDocument()
    expect(evidence()).toHaveTextContent('The latest answer has no exhibit.')
  })

  it('follows the answer whose exhibit is open', async () => {
    const { user, api } = setup(
      '/app/p/p1/t/t1',
      { messages: { t1: [...exchange(1), ...exchange(2)] } },
      { 'GET /api/messages/a2/trace': () => json(trace({ query: 'Second question' })) },
    )
    expect(await screen.findByText('Second question')).toBeInTheDocument()
    expect(api.made(TRACE)).toHaveLength(0)
    await user.click(screen.getAllByRole('button', { name: 'Exhibit 1' })[0])
    expect(await screen.findByText('Which status codes forbid a body?')).toBeInTheDocument()
    expect(screen.queryByText('Second question')).not.toBeInTheDocument()
  })

  /** An older answer without an exhibit, and a cited one after it. */
  const olderThenCited = (content: string) => ({
    messages: {
      t1: [userMessage('u0', 'Lost?'), answerMessage('a0', content), ...exchange(1)],
    },
  })
  const oldTrace = { 'GET /api/messages/a0/trace': () => json(trace({ query: 'The old one' })) }

  it.each([
    ['refusal', NOT_FOUND],
    ['uncited answer', 'Trust me.'],
    ['no-documents reply', NO_DOCUMENTS],
  ])('shows the trace of an older %s when asked', async (_kind, content) => {
    const { user, api } = setup('/app/p/p1/t/t1', olderThenCited(content), oldTrace)
    const button = await how('Lost?')
    expect(api.made('GET /api/messages/a0/trace')).toHaveLength(0)
    await user.click(button)

    expect(await screen.findByText('The old one')).toBeInTheDocument()
    expect(tracePanel('Lost?')).toHaveTextContent('The old one')
    expect(screen.getByRole('heading', { name: 'How this answer was found' })).toHaveFocus()
    expect(button).toHaveAttribute('aria-current', 'true')
    expect(await how('Question 1?')).not.toHaveAttribute('aria-current')
  })

  it('follows the sheet again once an exhibit is opened', async () => {
    const { user } = setup('/app/p/p1/t/t1', olderThenCited(NOT_FOUND), oldTrace)
    await user.click(await how('Lost?'))
    await screen.findByText('The old one')
    await user.click(screen.getByRole('button', { name: 'Exhibit 2' }))
    expect(await screen.findByText('Which status codes forbid a body?')).toBeInTheDocument()
    expect(tracePanel('Question 1?')).toBeInTheDocument()
    expect(screen.queryByText('The old one')).not.toBeInTheDocument()
  })

  it('can go back to an uncited latest answer after an older exhibit was opened', async () => {
    const { user } = setup(
      '/app/p/p1/t/t1',
      {
        messages: {
          t1: [...exchange(1), userMessage('u2', 'And?'), answerMessage('a2', 'Trust me.')],
        },
      },
      { 'GET /api/messages/a2/trace': () => json(trace({ query: 'The latest one' })) },
    )
    expect(await screen.findByText('The latest one')).toBeInTheDocument()
    await user.click(screen.getByRole('button', { name: 'Exhibit 1' }))
    expect(await screen.findByText('Which status codes forbid a body?')).toBeInTheDocument()

    await user.click(await how('And?'))
    expect(await screen.findByText('The latest one')).toBeInTheDocument()
    expect(tracePanel('And?')).toBeInTheDocument()
    // The sheet keeps the exhibit that was opened.
    expect(within(evidence()).getByRole('tab', { name: 'Exhibit 1' })).toBeInTheDocument()
  })

  it('says how long traces are kept when the trace is gone', async () => {
    setup('/app/p/p1/t/t1', history(), {
      [TRACE]: () => json({ detail: 'trace not found' }, 404),
    })
    expect(await screen.findByText(/Traces are kept for 30 days/)).toBeInTheDocument()
  })

  it('names any other failure to read the trace, and retries', async () => {
    let fail = true
    const { user } = setup('/app/p/p1/t/t1', history(), {
      [TRACE]: () => (fail ? json({ detail: 'slow down' }, 429) : json(trace())),
    })
    expect(await screen.findByText('Too many requests')).toBeInTheDocument()
    fail = false
    await user.click(screen.getByRole('button', { name: 'Try again' }))
    expect(await screen.findByText('Which status codes forbid a body?')).toBeInTheDocument()
  })

  it('does not ask for a trace the history says is not there', async () => {
    const [question, answer] = exchange(1)
    const { api } = setup('/app/p/p1/t/t1', {
      messages: { t1: [question, { ...answer, has_trace: false }] },
    })
    expect(await screen.findByText(/No trace is stored for this answer/)).toBeInTheDocument()
    expect(api.made(TRACE)).toHaveLength(0)
  })

  it('waits for the answer to finish before asking for its trace', async () => {
    const { api, stream, user } = setup(
      '/app/p/p1/t/t1',
      {},
      { 'GET /api/messages/a5/trace': () => json(trace({ query: 'standalone' })) },
    )
    await ask(user, 'What is a 204?')
    await stream.send('retrieval', retrieval())
    await stream.send('token', { text: 'A 204 ' })
    expect(screen.getByText('The trace appears when the answer is finished.')).toBeInTheDocument()
    expect(api.made('GET /api/messages/a5/trace')).toHaveLength(0)
    expect(howButtons()).toHaveLength(0)

    await stream.send('citations', finalAnswer)
    await stream.send('done', done)
    await stream.close()
    expect(await screen.findByText('standalone')).toBeInTheDocument()
  })

  it('has no trace section before anything is asked', async () => {
    setup('/app/p/p1')
    await screen.findByRole('heading', { name: 'Ask about these documents' })
    expect(traceHeading()).not.toBeInTheDocument()
  })
})

describe('Workspace: between 768 and 1280 px', () => {
  it('keeps the trace behind "How this was found" and reads it only then', async () => {
    screenWidth(1100)
    const { user, api } = setup('/app/p/p1/t/t1', history())
    const button = await how('Question 1?')
    expect(button).toHaveAttribute('aria-expanded', 'false')
    expect(traceHeading()).not.toBeInTheDocument()
    expect(screen.queryByRole('table')).not.toBeInTheDocument()
    expect(api.made(TRACE)).toHaveLength(0)

    await user.click(button)
    expect(button).toHaveAttribute('aria-expanded', 'true')
    expect(await screen.findByText('Which status codes forbid a body?')).toBeInTheDocument()
    expect(
      screen.getByRole('region', { name: 'How this was found: Question 1?' }),
    ).toHaveTextContent('Which status codes forbid a body?')
    await user.click(button)
    expect(screen.queryByText('Which status codes forbid a body?')).not.toBeInTheDocument()
  })

  it('keeps the rail and the exhibit sheet on the page', async () => {
    screenWidth(800)
    const { user } = setup('/app/p/p1/t/t1', history())
    await user.click(await screen.findByRole('button', { name: 'Exhibit 2' }))
    expect(screen.getByRole('navigation', { name: 'Workspace' })).toBeInTheDocument()
    expect(evidence()).toBeInTheDocument()
    expect(screen.queryByRole('dialog')).not.toBeInTheDocument()
    expect(screen.queryByRole('button', { name: 'Threads and sources' })).not.toBeInTheDocument()
  })

  it.each([800, 1100])('opens a long passage at the marked sentence at %i px', async (width) => {
    screenWidth(width)
    // A box 400 px tall with the mark far below it.
    vi.spyOn(Element.prototype, 'getBoundingClientRect').mockImplementation(function (
      this: Element,
    ) {
      const top = this.tagName === 'MARK' ? 900 : 0
      return { top, bottom: top + 20 } as DOMRect
    })
    vi.spyOn(Element.prototype, 'clientHeight', 'get').mockReturnValue(400)
    setup('/app/p/p1/t/t1', history())
    await waitFor(() =>
      expect(within(evidence()).getByRole('tabpanel').scrollTop).toBeGreaterThan(500),
    )
    expect(within(evidence()).getByRole('tabpanel')).toHaveClass('overflow-y-auto')
  })

  it('offers no trace for an answer still being written, nor for a bare question', async () => {
    screenWidth(1100)
    const { stream, user } = setup('/app/p/p1/t/t1', {
      messages: { t1: [userMessage('u0', 'Lost?')] },
    })
    await screen.findByText('No answer was stored for this question.')
    await ask(user, 'What is a 204?')
    await stream.send('retrieval', retrieval())
    expect(howButtons()).toHaveLength(0)
  })
})

describe('Workspace: on a phone', () => {
  const menuButton = () => screen.findByRole('button', { name: 'Threads and sources' })
  const sheet = () => screen.queryByRole('dialog', { name: 'Exhibit' })

  it('puts the rail in a drawer, closed at first', async () => {
    screenWidth(390)
    const { user } = setup('/app/p/p1/t/t1')
    const button = await menuButton()
    expect(screen.queryByRole('navigation', { name: 'Workspace' })).not.toBeInTheDocument()
    expect(screen.getByText('Test user')).toBeInTheDocument()

    await user.click(button)
    const drawer = screen.getByRole('dialog', { name: 'Threads and sources' })
    expect(within(drawer).getByRole('navigation', { name: 'Workspace' })).toBeInTheDocument()
    expect(within(drawer).getByRole('button', { name: 'Close' })).toHaveFocus()

    await user.keyboard('{Escape}')
    expect(screen.queryByRole('dialog')).not.toBeInTheDocument()
    expect(button).toHaveFocus()
  })

  it('closes the drawer when a thread is chosen', async () => {
    screenWidth(390)
    const { user, router } = setup('/app/p/p1/t/t1')
    await user.click(await menuButton())
    await user.click(await screen.findByRole('link', { name: 'Redirects' }))
    await waitFor(() => expect(router.state.location.pathname).toBe('/app/p/p1/t/t2'))
    expect(screen.queryByRole('dialog')).not.toBeInTheDocument()
    expect(await menuButton()).toHaveFocus()
  })

  it('closes the drawer with its Close button', async () => {
    screenWidth(390)
    const { user } = setup('/app/p/p1/t/t1')
    await user.click(await menuButton())
    await user.click(screen.getByRole('button', { name: 'Close' }))
    expect(screen.queryByRole('dialog')).not.toBeInTheDocument()
  })

  it('keeps the drawer open when Escape only leaves a rename', async () => {
    screenWidth(390)
    const { user } = setup('/app/p/p1/t/t1')
    await user.click(await menuButton())
    await user.click(await screen.findByRole('button', { name: 'Rename Message bodies' }))
    await user.keyboard('{Escape}')
    expect(screen.queryByRole('textbox', { name: 'Thread name' })).not.toBeInTheDocument()
    expect(screen.getByRole('dialog', { name: 'Threads and sources' })).toBeInTheDocument()
  })

  it('opens no exhibit until one is chosen', async () => {
    screenWidth(390)
    const { api } = setup('/app/p/p1/t/t1', history())
    expect(await screen.findByRole('button', { name: 'Exhibit 1' })).toHaveAttribute(
      'aria-pressed',
      'false',
    )
    expect(screen.queryByRole('dialog')).not.toBeInTheDocument()
    expect(screen.queryByRole('region', { name: 'Evidence' })).not.toBeInTheDocument()
    expect(api.made('GET /api/chunks/c1')).toHaveLength(0)
  })

  it('opens a bottom sheet from a marker and gives focus back on Escape', async () => {
    screenWidth(390)
    const { user } = setup('/app/p/p1/t/t1', history())
    const marker = await screen.findByRole('button', { name: 'Exhibit 2' })
    await user.click(marker)

    const dialog = sheet()!
    expect(within(dialog).getByRole('tablist')).toHaveAttribute('aria-orientation', 'horizontal')
    expect(within(dialog).getByRole('tab', { name: 'Exhibit 2' })).toHaveFocus()
    await waitFor(() => expect(dialog).toHaveTextContent('Stored passage 2.'))
    expect(marker).toHaveAttribute('aria-pressed', 'true')

    // Another number, from the tabs across the top.
    await user.keyboard('{ArrowLeft}')
    await waitFor(() => expect(dialog).toHaveTextContent('Stored passage 1.'))

    await user.keyboard('{Escape}')
    expect(sheet()).not.toBeInTheDocument()
    expect(marker).toHaveFocus()
    expect(marker).toHaveAttribute('aria-pressed', 'false')
  })

  it('opens it from a list row, and Close gives focus back to the row', async () => {
    screenWidth(390)
    const { user } = setup('/app/p/p1/t/t1', history())
    const list = await screen.findByRole('list', { name: 'Exhibits cited' })
    const row = within(list).getByRole('button', { name: /Exhibit 1/ })
    // As in Safari, where a click does not focus the button.
    fireEvent.click(row)
    await user.click(within(sheet()!).getByRole('button', { name: 'Close' }))
    expect(sheet()).not.toBeInTheDocument()
    expect(row).toHaveFocus()
  })

  it('drops the sheet and drawer on a wider screen, keeping the typed question', async () => {
    const screenSize = screenWidth(390)
    const { user } = setup('/app/p/p1/t/t1', history())
    await user.type(await box(), 'half a thought')
    await user.click(screen.getByRole('button', { name: 'Exhibit 2' }))
    screenSize.resize(1440)
    expect(screen.queryByRole('dialog')).not.toBeInTheDocument()
    expect(screen.getByRole('navigation', { name: 'Workspace' })).toBeInTheDocument()
    expect(await box()).toHaveValue('half a thought')

    screenSize.resize(390)
    expect(sheet()).not.toBeInTheDocument()
    expect(await box()).toHaveValue('half a thought')
  })

  it('does not bring the sheet back after the browser goes back and forward', async () => {
    screenWidth(390)
    const { user, router } = setup('/app/p/p1/t/t1', history())
    await user.click(await screen.findByRole('button', { name: 'Exhibit 2' }))
    await act(() => router.navigate('/app/p/p1/t/t2'))
    expect(sheet()).not.toBeInTheDocument()
    await act(() => router.navigate('/app/p/p1/t/t1'))
    await screen.findByRole('button', { name: 'Exhibit 2' })
    expect(sheet()).not.toBeInTheDocument()
  })

  it('keeps the trace behind "How this was found"', async () => {
    screenWidth(390)
    const { user } = setup('/app/p/p1/t/t1', history())
    await user.click(await how('Question 1?'))
    expect(await screen.findByRole('table')).toBeInTheDocument()
  })
})
