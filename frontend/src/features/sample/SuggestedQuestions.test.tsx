import { screen, waitFor, within } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { describe, expect, it, vi } from 'vitest'
import type { Schema } from '@/api/client'
import { project, thread } from '@/features/chat/fixtures'
import { document as doc, source } from '@/features/sources/fixtures'
import { fakeApi, json } from '@/test/fakeApi'
import { fakeStream } from '@/test/fakeStream'
import { renderRoute } from '@/test/render'
import { isSampleSource, SAMPLE_QUESTIONS, SAMPLE_SOURCE } from './sample'

vi.mock('@/auth/provider', () => import('@/auth/provider.stub'))

const { type: _, schedule: __, ...gitConfig } = SAMPLE_SOURCE
const sample = source({ type: 'git', config: { type: 'git', ...gitConfig } })
const other = source()

type State = {
  sources?: Schema['SourceOut'][]
  documents?: Schema['DocumentOut'][]
  threads?: Schema['ThreadOut'][]
}

function setup({ sources = [sample], documents = [doc()], threads = [] }: State = {}) {
  const stream = fakeStream()
  const page = (items: unknown[]) => json({ items, next_cursor: null })
  const api = fakeApi({
    'GET /api/projects': () => json([project()]),
    'GET /api/projects/p1': () => json(project()),
    'GET /api/projects/p1/sources': () => json(sources),
    'GET /api/projects/p1/documents': () => json(documents),
    'GET /api/projects/p1/threads': () => page(threads),
    'GET /api/threads/t9/messages': () => page([]),
    'POST /api/projects/p1/threads': () => json(thread({ id: 't9', title: 'New chat' }), 201),
    'POST /api/threads/t9/messages': stream.respond,
  })
  renderRoute('/app/p/p1')
  return { api, stream, user: userEvent.setup() }
}

const suggestions = () => screen.queryByRole('list', { name: 'Suggested questions' })

describe('Suggested questions', () => {
  it('offers the three sample questions in a new sample project', async () => {
    setup()
    const list = await screen.findByRole('list', { name: 'Suggested questions' })
    expect(within(list).getAllByRole('button').map((b) => b.textContent)).toEqual(
      SAMPLE_QUESTIONS,
    )
  })

  it('sends a suggestion as the question, the way the composer does', async () => {
    const { api, user } = setup()
    await screen.findByRole('list', { name: 'Suggested questions' })
    await user.click(screen.getByRole('button', { name: SAMPLE_QUESTIONS[0] }))

    expect(await screen.findByRole('heading', { name: SAMPLE_QUESTIONS[0] })).toBeInTheDocument()
    await waitFor(() => expect(api.made('POST /api/threads/t9/messages')).toHaveLength(1))
    expect(api.made('POST /api/threads/t9/messages')[0].body).toEqual({
      content: SAMPLE_QUESTIONS[0],
    })
    expect(api.made('POST /api/projects/p1/threads')).toHaveLength(1)
    expect(suggestions()).not.toBeInTheDocument()
  })

  it('is not offered in a project without the sample source', async () => {
    setup({ sources: [other] })
    expect(await screen.findByRole('heading', { name: 'Ask about these documents' })).toBeVisible()
    expect(suggestions()).not.toBeInTheDocument()
  })

  it('is not offered before a document is ready', async () => {
    setup({ documents: [doc({ status: 'parsing', chunk_count: 0 })] })
    expect(await screen.findByRole('heading', { name: 'No documents ready yet' })).toBeVisible()
    expect(suggestions()).not.toBeInTheDocument()
  })

  it('is not offered once the project has conversations', async () => {
    setup({ threads: [thread()] })
    expect(await screen.findByRole('link', { name: 'Message bodies' })).toBeInTheDocument()
    expect(screen.getByRole('heading', { name: 'Ask about these documents' })).toBeVisible()
    expect(suggestions()).not.toBeInTheDocument()
  })
})

describe('isSampleSource', () => {
  it('matches the sample repository at its commit, with or without .git', () => {
    expect(isSampleSource(sample)).toBe(true)
    const dotGit = source({
      type: 'git',
      config: { type: 'git', ...gitConfig, url: `${gitConfig.url}.git` },
    })
    expect(isSampleSource(dotGit)).toBe(true)
  })

  it('does not match another commit, repository or kind of source', () => {
    const at = (config: Partial<typeof gitConfig>) =>
      source({ type: 'git', config: { type: 'git', ...gitConfig, ...config } })
    expect(isSampleSource(at({ ref: 'main' }))).toBe(false)
    expect(isSampleSource(at({ url: 'https://github.com/encode/httpcore' }))).toBe(false)
    expect(isSampleSource(other)).toBe(false)
  })
})
