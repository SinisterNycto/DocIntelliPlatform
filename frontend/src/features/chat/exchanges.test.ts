import { describe, expect, it } from 'vitest'
import { buildExchanges, type LiveTurn } from './exchanges'
import { answerMessage, exchange, passage, userMessage } from './fixtures'
import { applyEvent, endOfStream, startTurn, type Turn } from './turn'

const retrieved = (turn: Turn): Turn =>
  applyEvent(turn, {
    type: 'retrieval',
    data: {
      thread_id: 't1',
      user_message_id: 'u2',
      message_id: 'a2',
      query: 'q',
      passages: [passage(1)],
    },
  })
const done = (turn: Turn): Turn =>
  applyEvent(turn, {
    type: 'done',
    data: { message_id: 'a2', grounded: false, refused: false },
  })

const live = (
  turn: Turn,
  userMessageId: string | null = 'u2',
  rest: Partial<LiveTurn> = {},
): LiveTurn[] => [
  {
    turn,
    userMessageId,
    key: 'run-1',
    sentAt: Date.parse('2026-11-20T10:00:00Z'),
    seen: new Set(['u1', 'a1']),
    ...rest,
  },
]
const keys = new Map([['a2', 'run-1']])
const summary = (list: ReturnType<typeof buildExchanges>) =>
  list.map((e) => `${e.key}|${e.question}|${e.state}|${e.message ? 'stored' : 'live'}`)

describe('buildExchanges', () => {
  it('pairs each stored question with its answer', () => {
    expect(summary(buildExchanges(exchange(1), [], new Map()))).toEqual([
      'a1|Question 1?|grounded|stored',
    ])
  })

  it('keeps a question without an answer, and an answer whose question is on an older page', () => {
    const history = [answerMessage('a0', 'Text'), userMessage('u1', 'Alone?')]
    expect(summary(buildExchanges(history, [], new Map()))).toEqual([
      'a0||uncited|stored',
      'u1|Alone?|unanswered|live',
    ])
  })

  it('does not repeat a question read back while its answer is being written', () => {
    const history = [...exchange(1), userMessage('u2', 'Question 2?')]
    expect(
      summary(buildExchanges(history, live(retrieved(startTurn('Question 2?'))), keys)),
    ).toEqual(['a1|Question 1?|grounded|stored', 'run-1|Question 2?|waiting|live'])
    // Before `retrieval` says which message it is, it is known by its text.
    expect(summary(buildExchanges(history, live(startTurn(' Question 2? '), null), keys))).toEqual([
      'a1|Question 1?|grounded|stored',
      'run-1| Question 2? |waiting|live',
    ])
  })

  it('shows the live turn until the finished answer is in the history, under one key', () => {
    const turn = done(retrieved(startTurn('Question 2?')))
    const before = [userMessage('u2', 'Question 2?')]
    expect(summary(buildExchanges(before, live(turn), keys))).toEqual([
      'run-1|Question 2?|uncited|live',
    ])
    const after = [...before, answerMessage('a2', 'Stored text')]
    expect(summary(buildExchanges(after, live(turn), keys))).toEqual([
      'run-1|Question 2?|uncited|stored',
    ])
  })

  it('shows an unfinished turn instead of a stored copy of it', () => {
    const history = [userMessage('u2', 'Question 2?'), answerMessage('a2', 'Stored text')]
    expect(
      summary(buildExchanges(history, live(retrieved(startTurn('Question 2?'))), keys)),
    ).toEqual(['run-1|Question 2?|waiting|live'])
  })

  // The connection dropped before `retrieval`: the turn knows none of its message ids, but the
  // server has stored the question and an interrupted answer.
  const dropped = () => endOfStream(startTurn('Question 2?'))
  const interrupted = [
    userMessage('u2', 'Question 2?'),
    answerMessage('a2', '', { status: 'incomplete' }),
  ]

  it('knows a dropped turn in the history by its question', () => {
    const history = [...exchange(1), ...interrupted]
    expect(summary(buildExchanges(history, live(dropped(), null), new Map()))).toEqual([
      'a1|Question 1?|grounded|stored',
      'run-1|Question 2?|incomplete|stored',
    ])
    // Without a record of what was there before, the time of the send decides.
    const unknown = live(dropped(), null, { seen: null })
    expect(summary(buildExchanges(history, unknown, new Map()))).toEqual([
      'a1|Question 1?|grounded|stored',
      'run-1|Question 2?|incomplete|stored',
    ])
  })

  it('does not take an exchange from before the send for the dropped turn', () => {
    const history = [...interrupted]
    const before = live(dropped(), null, { seen: new Set(['u2', 'a2']) })
    expect(summary(buildExchanges(history, before, new Map()))).toEqual([
      'a2|Question 2?|incomplete|stored',
      'run-1|Question 2?|error|live',
    ])
    const later = live(dropped(), null, {
      seen: null,
      sentAt: Date.parse('2026-11-21T10:00:00Z'),
    })
    expect(summary(buildExchanges(history, later, new Map()))).toEqual([
      'a2|Question 2?|incomplete|stored',
      'run-1|Question 2?|error|live',
    ])
  })

  it('keeps an earlier finished turn until the history has it', () => {
    const first = live(done(retrieved(startTurn('Question 2?'))))[0]
    const second = { ...live(startTurn('Question 3?'), null)[0], key: 'run-2' }
    expect(summary(buildExchanges(exchange(1), [first, second], keys))).toEqual([
      'a1|Question 1?|grounded|stored',
      'run-1|Question 2?|uncited|live',
      'run-2|Question 3?|waiting|live',
    ])
    const history = [
      ...exchange(1),
      userMessage('u2', 'Question 2?'),
      answerMessage('a2', 'Stored text'),
      userMessage('u3', 'Question 3?'),
    ]
    expect(summary(buildExchanges(history, [first, second], keys))).toEqual([
      'a1|Question 1?|grounded|stored',
      'run-1|Question 2?|uncited|stored',
      'run-2|Question 3?|waiting|live',
    ])
  })
})
