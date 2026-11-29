import { describe, expect, it } from 'vitest'
import type { Schema } from '@/api/client'
import type { StreamEvent } from '@/api/stream'
import answerPy from '../../../../backend/app/rag/answer.py?raw'
import citationsPy from '../../../../backend/app/rag/citations.py?raw'
import {
  applyEvent,
  endOfStream,
  NO_DOCUMENTS,
  NOT_FOUND,
  startTurn,
  stateOfMessage,
  type Turn,
} from './turn'

const passage: Schema['PassageOut'] = {
  n: 1,
  chunk_id: 'c1',
  document_id: 'd1',
  label: 'Guide',
  url: null,
  page: null,
  heading_path: ['Intro'],
  text: 'Text.',
}
const citation: Schema['CitationOut'] = {
  n: 1,
  chunk_id: 'c1',
  document_id: 'd1',
  label: 'Guide',
  heading_path: [],
}

const retrieval: StreamEvent = {
  type: 'retrieval',
  data: {
    thread_id: 'th1',
    user_message_id: 'u1',
    message_id: 'm1',
    query: 'standalone question',
    passages: [passage],
  },
}
const token = (text: string): StreamEvent => ({ type: 'token', data: { text } })
const citations = (content: string): StreamEvent => ({
  type: 'citations',
  data: { content, citations: [citation] },
})
const done = (grounded: boolean, refused = false): StreamEvent => ({
  type: 'done',
  data: { message_id: 'm1', grounded, refused },
})
const failed = (message_id: string | null): StreamEvent => ({
  type: 'error',
  data: { code: 'llm_timeout', message: 'The model timed out.', message_id },
})

const run = (...events: StreamEvent[]) => events.reduce(applyEvent, startTurn('why?'))

describe('startTurn', () => {
  it('is waiting, with nothing yet', () => {
    expect(startTurn('why?')).toEqual({
      question: 'why?',
      state: 'waiting',
      query: null,
      passages: [],
      content: '',
      citations: [],
      messageId: null,
      error: null,
    } satisfies Turn)
  })
})

describe('applyEvent', () => {
  it('keeps the passages and waits for the answer after retrieval', () => {
    expect(run(retrieval)).toMatchObject({
      question: 'why?',
      state: 'waiting',
      query: 'standalone question',
      passages: [passage],
      messageId: 'm1',
      content: '',
    })
  })

  it('appends tokens', () => {
    expect(run(retrieval, token('Hello '), token('world [1] [9]'))).toMatchObject({
      state: 'streaming',
      content: 'Hello world [1] [9]',
    })
  })

  it('replaces the content with the validated answer', () => {
    expect(run(retrieval, token('Hello [1] [9]'), citations('Hello [1]'))).toMatchObject({
      state: 'streaming',
      content: 'Hello [1]',
      citations: [citation],
    })
  })

  it('does not change the turn it was given', () => {
    const before = run(retrieval, token('a'))
    const copy = structuredClone(before)
    applyEvent(before, token('b'))
    expect(before).toEqual(copy)
  })

  it.each([
    ['grounded', true, false],
    ['refused', false, true],
    ['uncited', false, false],
  ] as const)('is %s when done says so', (state, grounded, refused) => {
    const turn = run(retrieval, token('Answer'), citations('Answer'), done(grounded, refused))
    expect(turn).toMatchObject({ state, content: 'Answer', messageId: 'm1', error: null })
  })

  it('is no-documents when there was nothing to read', () => {
    const turn = run(retrieval, token(NO_DOCUMENTS), citations(NO_DOCUMENTS), done(false))
    expect(turn.state).toBe('no-documents')
  })

  it('keeps the streamed text on an error', () => {
    expect(run(retrieval, token('Half an '), token('answer'), failed('m1'))).toMatchObject({
      state: 'error',
      content: 'Half an answer',
      passages: [passage],
      messageId: 'm1',
      error: { code: 'llm_timeout', message: 'The model timed out.' },
    })
  })

  it('has no message id when the failed answer was not stored', () => {
    expect(run(retrieval, token('a'), failed(null)).messageId).toBeNull()
  })

  it('takes an error before retrieval', () => {
    expect(run(failed(null))).toMatchObject({ state: 'error', content: '' })
  })
})

describe('endOfStream', () => {
  const lost = 'The connection ended before the answer finished.'

  it('is an error that keeps the text when the answer was streaming', () => {
    const turn = run(retrieval, token('Half é →'))
    expect(endOfStream(turn)).toEqual({
      ...turn,
      state: 'error',
      error: { code: 'connection_lost', message: lost },
    })
  })

  it('is an error when nothing had arrived', () => {
    expect(endOfStream(startTurn('why?'))).toMatchObject({
      state: 'error',
      content: '',
      error: { message: lost },
    })
  })

  it('is an error when only done is missing', () => {
    const turn = endOfStream(run(retrieval, token('a'), citations('a [1]')))
    expect(turn).toMatchObject({ state: 'error', content: 'a [1]', citations: [citation] })
  })

  it.each([
    ['grounded', run(retrieval, token('a'), done(true))],
    ['refused', run(retrieval, token('a'), done(false, true))],
    ['uncited', run(retrieval, token('a'), done(false))],
    ['no-documents', run(token(NO_DOCUMENTS), done(false))],
    ['error', run(retrieval, failed(null))],
  ])('leaves a finished %s turn as it is', (_state, turn) => {
    expect(endOfStream(turn)).toBe(turn)
  })
})

describe('stateOfMessage', () => {
  const message = (over: Partial<Schema['MessageOut']>): Schema['MessageOut'] => ({
    id: 'm1',
    thread_id: 'th1',
    role: 'assistant',
    content: 'An answer [1]',
    citations: [],
    grounded: false,
    status: 'complete',
    has_trace: true,
    created_at: '2026-11-29T00:00:00Z',
    ...over,
  })

  it.each(['error', 'incomplete'] as const)('puts the status %s first', (status) => {
    for (const content of ['text', NO_DOCUMENTS, NOT_FOUND]) {
      expect(stateOfMessage(message({ status, content, grounded: true }))).toBe(status)
    }
  })

  it('knows the answer for no documents', () => {
    expect(stateOfMessage(message({ content: NO_DOCUMENTS }))).toBe('no-documents')
  })

  it.each([
    NOT_FOUND,
    NOT_FOUND.toUpperCase(),
    NOT_FOUND.slice(0, -1),
    `"${NOT_FOUND}"`,
    `“${NOT_FOUND}”`,
    `**${NOT_FOUND.slice(0, -1)}**!\n`,
    `_'${NOT_FOUND}'_`,
    `${NOT_FOUND} [1]`,
    `${NOT_FOUND.slice(0, -1)} [1, 2].`,
  ])('reads %j as a refusal', (content) => {
    expect(stateOfMessage(message({ content }))).toBe('refused')
  })

  it.each([
    `${NOT_FOUND} But [1] says otherwise.`,
    `I think: ${NOT_FOUND}`,
    `\`${NOT_FOUND}\``,
    `(${NOT_FOUND})`,
  ])('does not read %j as a refusal', (content) => {
    expect(stateOfMessage(message({ content }))).toBe('uncited')
  })

  it('is grounded or uncited by the stored flag', () => {
    expect(stateOfMessage(message({ grounded: true }))).toBe('grounded')
    expect(stateOfMessage(message({ grounded: false }))).toBe('uncited')
    expect(stateOfMessage(message({ grounded: null }))).toBe('uncited')
  })
})

describe('the sentences shared with the backend', () => {
  // Python joins adjacent string literals; do the same before looking.
  const joined = (source: string) => source.replace(/"\s*\n\s*f?"/g, '')

  it('has the refusal sentence of citations.py', () => {
    expect(joined(citationsPy)).toContain(`"${NOT_FOUND}"`)
  })

  it('has the no-documents sentence of answer.py', () => {
    expect(joined(answerPy)).toContain(`"${NO_DOCUMENTS}"`)
  })
})
