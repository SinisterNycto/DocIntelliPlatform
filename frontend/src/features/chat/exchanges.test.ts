import { describe, expect, it } from 'vitest'
import { buildExchanges } from './exchanges'
import { answerMessage, exchange, passage, userMessage } from './fixtures'
import { applyEvent, startTurn, type Turn } from './turn'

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

const live = (turn: Turn, userMessageId: string | null = 'u2') => ({
  turn,
  userMessageId,
  key: 'run-1',
})
const keys = new Map([['a2', 'run-1']])
const summary = (list: ReturnType<typeof buildExchanges>) =>
  list.map((e) => `${e.key}|${e.question}|${e.state}|${e.message ? 'stored' : 'live'}`)

describe('buildExchanges', () => {
  it('pairs each stored question with its answer', () => {
    expect(summary(buildExchanges(exchange(1), null, new Map()))).toEqual([
      'a1|Question 1?|grounded|stored',
    ])
  })

  it('keeps a question without an answer, and an answer whose question is on an older page', () => {
    const history = [answerMessage('a0', 'Text'), userMessage('u1', 'Alone?')]
    expect(summary(buildExchanges(history, null, new Map()))).toEqual([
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
})
