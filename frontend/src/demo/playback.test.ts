import { describe, expect, it } from 'vitest'
import { applyEvent, startTurn } from '@/features/chat/turn'
import { firstTokenMs, playback, recordedRuns, type Run } from './playback'

const token = (t_ms: number, text: string) => ({ t_ms, event: 'token', data: { text } })

const run = {
  events: [
    { t_ms: 1500, event: 'retrieval', data: { query: 'q', passages: [], message_id: 'm' } },
    token(7000, 'a'),
    token(7040, 'b'),
    token(7080, 'c'),
    { t_ms: 9000, event: 'done', data: { message_id: 'm', grounded: false, refused: false } },
  ],
}

describe('playback', () => {
  it('caps every wait at the limit, the first one too, and keeps shorter ones', () => {
    const steps = playback(run, { maxGapMs: 600 })

    expect(steps.map((step) => step.at)).toEqual([600, 1200, 1240, 1280, 1880])
  })

  it('caps at 600 ms unless told otherwise', () => {
    expect(playback(run).map((step) => step.at)).toEqual([600, 1200, 1240, 1280, 1880])
  })

  it('keeps the events in their recorded order', () => {
    expect(playback(run).map((step) => [step.event.type, step.event.data])).toEqual(
      run.events.map((e) => [e.event, e.data]),
    )
  })

  it('reads the real time to the first token, whatever the replay shortens', () => {
    expect(firstTokenMs(run)).toBe(7000)
  })
})

// The committed recording, as eval/tools/record_demo.py wrote it.
describe('the recorded runs', () => {
  const end = (r: Run) =>
    playback(r).reduce((turn, step) => applyEvent(turn, step.event), startTurn(r.question))

  it('are one cited answer and one refusal, in that order', () => {
    expect(recordedRuns.map((r) => r.id)).toEqual(['cited', 'refused'])
    expect(recordedRuns.map((r) => end(r).state)).toEqual(['grounded', 'refused'])
    expect(end(recordedRuns[0]).citations.length).toBeGreaterThan(0)
    expect(end(recordedRuns[1]).citations).toEqual([])
  })

  it('have the passage of every exhibit, and a trace by the recorded model', () => {
    for (const r of recordedRuns) {
      const turn = end(r)
      const passages = turn.passages.map((p) => p.chunk_id)
      for (const citation of turn.citations) expect(passages).toContain(citation.chunk_id)
      expect(r.trace.message_id).toBe(turn.messageId)
      expect(r.trace.models.llm).toBe(r.model)
      expect(firstTokenMs(r)).toBeGreaterThan(0)
    }
  })

  it('hold no user id or credential', () => {
    expect(JSON.stringify(recordedRuns)).not.toMatch(/"user_id"|authorization|Bearer /i)
  })
})
