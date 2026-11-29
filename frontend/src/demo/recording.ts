// The two recorded answers the landing page shows. Public: it imports only types from the API.
import type { Schema } from '@/api/client'
import type { StreamEvent } from '@/api/stream'
import { applyEvent, startTurn } from '@/features/chat/turn'
import runs from './runs.json'

/** One real answer, as `eval/tools/record_demo.py` wrote it. Never edited by hand. */
export type Run = {
  id: 'cited' | 'refused'
  question: string
  recorded_at: string
  model: string
  corpus: string
  /** `t_ms` counts from when the question was sent. */
  events: { t_ms: number; event: string; data: unknown }[]
  trace: Schema['TraceOut']
}

export const recordedRuns = runs as unknown as Run[]

/** The turn as it ended: the recorded events applied in order. */
export const finalTurn = (run: Run) =>
  run.events.reduce(
    (turn, { event, data }) => applyEvent(turn, { type: event, data } as StreamEvent),
    startTurn(run.question),
  )
