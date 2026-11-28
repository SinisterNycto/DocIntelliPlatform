// What the thread shows: stored messages paired into questions and answers, plus the turn
// being written (or just written) in this tab, never the same exchange twice.
import type { Schema } from '@/api/client'
import { stateOfMessage, type AnswerState, type Turn } from './turn'

type Message = Schema['MessageOut']

export type LiveTurn = {
  turn: Turn
  /** Known from `retrieval` on. */
  userMessageId: string | null
  key: string
}

export type Exchange = {
  /** Stays the same when a turn written here becomes its stored copy. */
  key: string
  /** The answer's id; null until `retrieval` says it, or when nothing was stored. */
  messageId: string | null
  question: string
  /** `unanswered`: a question with no stored answer. */
  state: AnswerState | 'unanswered'
  content: string
  citations: Schema['CitationOut'][]
  /** The passages the stream sent, for a turn written here. */
  passages: Schema['PassageOut'][]
  error: { message: string } | null
  /** The stored answer; null while the turn is only known from the stream. */
  message: Message | null
}

const unanswered = (question: Message): Exchange => ({
  key: question.id,
  messageId: null,
  question: question.content,
  state: 'unanswered',
  content: '',
  citations: [],
  passages: [],
  error: null,
  message: null,
})

/** `history` oldest first; `keys` maps answers written in this tab to their turn's key. */
export function buildExchanges(
  history: Message[],
  live: LiveTurn | null,
  keys: ReadonlyMap<string, string>,
): Exchange[] {
  const turn = live?.turn ?? null
  const finished = turn !== null && turn.state !== 'waiting' && turn.state !== 'streaming'
  // Once the finished answer is in the history, the history's copy is the one shown.
  const stored = finished && history.some((m) => m.id === turn.messageId)
  const showLive = turn !== null && !stored

  let messages = history
  if (live && showLive) {
    messages = history.filter((m) => m.id !== live.turn.messageId && m.id !== live.userMessageId)
    // The question can be read back before `retrieval` has said which message it is.
    const last = messages.at(-1)
    if (
      !live.userMessageId &&
      last?.role === 'user' &&
      last.content === live.turn.question.trim()
    ) {
      messages = messages.slice(0, -1)
    }
  }

  const exchanges: Exchange[] = []
  let question: Message | null = null
  for (const message of messages) {
    if (message.role === 'user') {
      if (question) exchanges.push(unanswered(question))
      question = message
      continue
    }
    exchanges.push({
      key: keys.get(message.id) ?? message.id,
      messageId: message.id,
      // Empty when the question is on an older page.
      question: question?.content ?? '',
      state: stateOfMessage(message),
      content: message.content,
      citations: message.citations,
      passages: message.id === turn?.messageId ? turn.passages : [],
      error: message.error ?? null,
      message,
    })
    question = null
  }
  if (question) exchanges.push(unanswered(question))

  if (live && showLive) {
    const { question, state, content, citations, passages, error, messageId } = live.turn
    exchanges.push({
      key: live.key,
      messageId,
      question,
      state,
      content,
      citations,
      passages,
      error,
      message: null,
    })
  }
  return exchanges
}
