// Where a scrolling sheet opens, so that the marked sentence is read whole and nothing is
// left half under the sticky heading.

export type MarkView = {
  /** The mark's top and bottom, from the top of the scrolled content. */
  markTop: number
  markBottom: number
  /** The box's visible height. */
  height: number
  /** How much of the top the sticky heading covers, and of the bottom the label. */
  covered: number
  foot: number
  /** Tops of the passage's blocks, and of its lines. */
  blocks: number[]
  lines: number[]
}

export function scrollTopForMark(view: MarkView): number {
  const { markTop, markBottom, height, covered, foot } = view
  // The least scroll that shows the sentence's end, and the most that keeps its start.
  const least = markBottom - (height - foot)
  if (least <= 0) return 0
  const most = Math.max(0, markTop - covered)
  // A little further than needed, for what follows it.
  const wanted = Math.min(least + Math.min(least, height / 3), most)
  // The start of a block if one is in range, else of a line.
  for (const tops of [view.blocks, view.lines]) {
    const fits = tops.map((top) => top - covered).filter((at) => at >= least && at <= most)
    if (fits.length) {
      const off = (at: number) => Math.abs(at - wanted)
      return fits.reduce((best, at) => (off(at) < off(best) ? at : best))
    }
  }
  return wanted
}

const BLOCKS = 'p, pre, li, h3, h4, h5, h6, tr, blockquote'

/** The tops of the lines of text in `root`, as the browser laid them out. */
function lineTops(root: Element): number[] {
  const range = document.createRange()
  // jsdom lays nothing out.
  if (!range.getClientRects) return []
  const rects: DOMRect[] = []
  const walker = document.createTreeWalker(root, NodeFilter.SHOW_TEXT)
  while (walker.nextNode()) {
    range.selectNodeContents(walker.currentNode)
    rects.push(...range.getClientRects())
  }
  // Pieces of one line (code in a sentence) overlap: the line starts at the highest.
  const tops: number[] = []
  let bottom = -Infinity
  for (const rect of rects.sort((a, b) => a.top - b.top)) {
    if (rect.top >= bottom - 2) tops.push(rect.top)
    bottom = Math.max(bottom, rect.bottom)
  }
  return tops
}

/**
 * Scrolls `box` to the mark in `quote`, when the mark is below what shows. `covered` and
 * `foot` are the heights of what stays on top of the box's two edges.
 */
export function scrollToMark(box: HTMLElement, covered: number, foot: number) {
  const marks = [...box.querySelectorAll('mark')].map((mark) => mark.getBoundingClientRect())
  if (marks.length === 0) return
  // From a place on the screen to a distance from the top of the scrolled content.
  const origin = box.getBoundingClientRect().top + box.clientTop - box.scrollTop
  const quote = box.querySelector('.markdown')
  const at = scrollTopForMark({
    markTop: Math.min(...marks.map((rect) => rect.top)) - origin,
    markBottom: Math.max(...marks.map((rect) => rect.bottom)) - origin,
    height: box.clientHeight,
    covered,
    foot,
    blocks: quote
      ? [...quote.querySelectorAll(BLOCKS)].map((el) => el.getBoundingClientRect().top - origin)
      : [],
    lines: quote ? lineTops(quote).map((top) => top - origin) : [],
  })
  if (at > 0) box.scrollTop = at
}
