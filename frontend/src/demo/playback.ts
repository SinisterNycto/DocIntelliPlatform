// The recorded runs the landing page replays, and when to show each of their events.
// Public: it imports only types from the API.
import type { Schema } from '@/api/client'
import type { StreamEvent } from '@/api/stream'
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

export type Step = { at: number; event: StreamEvent }

/** The events in order, with no wait (before the first one either) longer than `maxGapMs`. */
export function playback(run: Pick<Run, 'events'>, { maxGapMs = 600 } = {}): Step[] {
  let at = 0
  return run.events.map(({ t_ms, event, data }, i) => {
    at += Math.min(t_ms - (run.events[i - 1]?.t_ms ?? 0), maxGapMs)
    return { at, event: { type: event, data } as StreamEvent }
  })
}

/** The recorded time to the first token. */
export const firstTokenMs = (run: Pick<Run, 'events'>) =>
  run.events.find((e) => e.event === 'token')?.t_ms ?? 0
