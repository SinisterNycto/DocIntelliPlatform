// One question and its answer, as a value built from the stream's events. Pure, and it imports
// only types from the API, so public pages can use it.

import type { Schema } from '@/api/client'
import type { StreamEvent } from '@/api/stream'

/** `app/rag/citations.py` */
export const NOT_FOUND = 'The answer to this question was not found in the ingested documentation.'
/** `app/rag/answer.py` */
export const NO_DOCUMENTS =
  "I don't have any documents to read from yet! Please ingest some documents first."

export type AnswerState =
  | 'waiting'
  | 'streaming'
  | 'grounded'
  | 'refused'
  | 'uncited'
  | 'no-documents'
  | 'error'
  | 'incomplete'

export type Turn = {
  question: string
  state: AnswerState
  query: string | null
  passages: Schema['PassageOut'][]
  content: string
  citations: Schema['CitationOut'][]
  /** Known from `retrieval` on; the message is only certainly stored once `done`. */
  messageId: string | null
  error: { code: string; message: string } | null
}

export function startTurn(question: string): Turn {
  return {
    question,
    state: 'waiting',
    query: null,
    passages: [],
    content: '',
    citations: [],
    messageId: null,
    error: null,
  }
}

export function applyEvent(turn: Turn, event: StreamEvent): Turn {
  switch (event.type) {
    case 'retrieval': {
      const { query, passages, message_id } = event.data
      return { ...turn, state: 'waiting', query, passages, messageId: message_id }
    }
    case 'token':
      return { ...turn, state: 'streaming', content: turn.content + event.data.text }
    case 'citations':
      // The validated answer replaces what was streamed.
      return { ...turn, content: event.data.content, citations: event.data.citations }
    case 'done': {
      const { message_id, grounded, refused } = event.data
      const state =
        turn.content === NO_DOCUMENTS
          ? 'no-documents'
          : refused
            ? 'refused'
            : grounded
              ? 'grounded'
              : 'uncited'
      return { ...turn, state, messageId: message_id }
    }
    case 'error': {
      const { code, message, message_id } = event.data
      return { ...turn, state: 'error', error: { code, message }, messageId: message_id }
    }
  }
}

/** To call when the events stop: a turn that never got `done` or `error` has failed. */
export function endOfStream(turn: Turn): Turn {
  if (turn.state !== 'waiting' && turn.state !== 'streaming') return turn
  const message = 'The connection ended before the answer finished.'
  return { ...turn, state: 'error', error: { code: 'connection_lost', message } }
}

// As `is_refusal` in `app/rag/citations.py`: quotes, bold, case, end punctuation and stray
// citation markers aside. (Code needs no special care: its backticks never match.)
const MARKER = / ?(?<![\p{L}\p{N}_])\[\d+(?:\s*,\s*\d+)*\]/gu
const DECORATION = /^["'“”‘’*_.! \t\n]+|["'“”‘’*_.! \t\n]+$/g
const normalize = (text: string) => text.replace(DECORATION, '').toLowerCase()

function isRefusal(answer: string): boolean {
  return normalize(answer.replace(MARKER, '')) === normalize(NOT_FOUND)
}

/** The state of a stored answer. */
export function stateOfMessage(m: Schema['MessageOut']): AnswerState {
  if (m.status !== 'complete') return m.status
  if (m.content === NO_DOCUMENTS) return 'no-documents'
  if (isRefusal(m.content)) return 'refused'
  return m.grounded ? 'grounded' : 'uncited'
}
