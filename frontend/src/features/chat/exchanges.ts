// What the thread shows: stored messages paired into questions and answers, plus the turns
// written in this tab that the history does not have yet, never the same exchange twice.
import type { Schema } from '@/api/client'
import { stateOfMessage, type AnswerState, type Turn } from './turn'

type Message = Schema['MessageOut']

export type LiveTurn = {
  turn: Turn
  /** Known from `retrieval` on. */
  userMessageId: string | null
  key: string
  /** When the question was sent (ms). */
  sentAt: number
  /** Ids of the messages known at that time; null when the history had not been read. */
  seen: ReadonlySet<string> | null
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

// How far behind this machine's clock the server's may be.
const CLOCK_SLACK_MS = 60_000

/** Whether `message` is the question of `live`, stored by that send and not an earlier one. */
function asks(message: Message | undefined, { turn, sentAt, seen }: LiveTurn): boolean {
  if (message?.role !== 'user' || message.content !== turn.question.trim()) return false
  return seen ? !seen.has(message.id) : Date.parse(message.created_at) >= sentAt - CLOCK_SLACK_MS
}

const finished = ({ state }: Turn) => state !== 'waiting' && state !== 'streaming'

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

/**
 * `history` oldest first; `turns` those written in this tab, oldest first (all but the last
 * finished); `keys` maps their answers to their keys.
 */
export function buildExchanges(
  history: Message[],
  turns: LiveTurn[],
  keys: ReadonlyMap<string, string>,
): Exchange[] {
  let messages = history
  const keyOf = new Map(keys)
  const passagesOf = new Map<string, Schema['PassageOut'][]>()
  const pending: LiveTurn[] = []

  for (const live of turns) {
    const { turn, userMessageId } = live
    let answerId = turn.messageId
    // A connection can drop before saying which messages it made. The server still stores
    // them: the last exchange, if it is new and asks this question.
    if (finished(turn) && !answerId && !userMessageId) {
      const answer = history.at(-1)
      if (answer?.role === 'assistant' && asks(history.at(-2), live)) {
        answerId = answer.id
        keyOf.set(answer.id, live.key)
      }
    }
    if (answerId) passagesOf.set(answerId, turn.passages)
    // Once a finished answer is in the history, the history's copy is the one shown.
    if (finished(turn) && history.some((m) => m.id === answerId)) continue

    messages = messages.filter((m) => m.id !== turn.messageId && m.id !== userMessageId)
    // The question can be read back before `retrieval` has said which message it is.
    if (!userMessageId && asks(messages.at(-1), live)) messages = messages.slice(0, -1)
    pending.push(live)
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
      key: keyOf.get(message.id) ?? message.id,
      messageId: message.id,
      // Empty when the question is on an older page.
      question: question?.content ?? '',
      state: stateOfMessage(message),
      content: message.content,
      citations: message.citations,
      passages: passagesOf.get(message.id) ?? [],
      error: message.error ?? null,
      message,
    })
    question = null
  }
  if (question) exchanges.push(unanswered(question))

  for (const { turn, key } of pending) {
    const { question, state, content, citations, passages, error, messageId } = turn
    exchanges.push({
      key,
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
