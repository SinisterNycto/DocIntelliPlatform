import { describe, expect, it } from 'vitest'
import { scrollTopForMark } from './scrollToMark'

// A 400 px box: the heading covers its top 80 px and the label its bottom 44 px.
const box = { height: 400, covered: 80, foot: 44, blocks: [], lines: [] }

describe('scrollTopForMark', () => {
  it('stays at the top when the marked sentence already shows', () => {
    expect(scrollTopForMark({ ...box, markTop: 200, markBottom: 250 })).toBe(0)
  })

  it('puts the start of a block under the heading when that keeps the sentence whole', () => {
    const at = scrollTopForMark({
      ...box,
      markTop: 900,
      markBottom: 960,
      blocks: [100, 620, 780, 900],
      lines: [650, 690, 721],
    })
    expect(at).toBe(780 - 80)
  })

  it('takes a whole line when no block starts near enough', () => {
    const at = scrollTopForMark({
      ...box,
      markTop: 900,
      markBottom: 960,
      blocks: [100],
      lines: [650, 690, 750, 790, 830],
    })
    // Between 604 and 820; the line nearest the preferred 735.
    expect(at).toBe(830 - 80)
  })

  it('opens a sentence taller than the room at its first line', () => {
    expect(
      scrollTopForMark({ ...box, markTop: 900, markBottom: 1400, blocks: [900], lines: [900, 940] }),
    ).toBe(900 - 80)
  })

  it('goes a third of the box past the sentence when it has no edge to go by', () => {
    expect(scrollTopForMark({ ...box, markTop: 900, markBottom: 920 })).toBeCloseTo(
      564 + 400 / 3,
      0,
    )
  })
})
