import type { Nodes } from 'mdast'
import { isComment, leaves, parseMarkdown, sentenceRanges, type Range } from './text'

const STOPWORDS = new Set(
  `a about above after again against all am an and any are as at be because been before being
  below between both but by can could d did do does doing don down during each few for from
  further had has have having he her here hers him his how i if in into is it its itself just ll
  m me more most my no nor not now of off on once only or other our ours out over own re s same
  she should so some such t than that the their theirs them then there these they this those
  through to too under until up ve very was we were what when where which while who whom why
  will with would you your yours`.split(/\s+/),
)

const contentWords = (text: string) =>
  new Set(
    (text.toLowerCase().match(/[\p{L}\p{N}]+/gu) ?? []).filter((word) => !STOPWORDS.has(word)),
  )

// `range` is null for text that is never marked: code, tables, raw HTML.
type Candidate = { text: string; range: Range | null }

function candidates(node: Nodes, source: string): Candidate[] {
  if (node.type === 'paragraph' || node.type === 'heading') {
    const parts = leaves(node, source)
    const text = parts.map((part) => part.text).join('')
    const offsets = parts.flatMap((part) => part.offsets)
    const ends = parts.flatMap((part) => part.ends)
    return sentenceRanges(text).map(({ start, end }) => ({
      text: text.slice(start, end),
      range: { start: offsets[start], end: ends[end - 1] },
    }))
  }
  if (node.type === 'code' || (node.type === 'html' && !isComment(node.value))) {
    return node.value.split('\n').map((text) => ({ text, range: null }))
  }
  if (node.type === 'tableRow') {
    const cells = node.children.map((cell) =>
      leaves(cell, source)
        .map((part) => part.text)
        .join(''),
    )
    return [{ text: cells.join(' '), range: null }]
  }
  return 'children' in node ? node.children.flatMap((child) => candidates(child, source)) : []
}

/**
 * The sentence of `passage` that shares the most words with `claim`, as offsets into
 * `passage`. Null when nothing is close enough, or the closest text is code or a table:
 * a weaker prose sentence is not offered in its place.
 */
export function closestSentence(claim: string, passage: string): Range | null {
  const wanted = contentWords(claim)
  let best: { shared: number; range: Range | null } = { shared: 0, range: null }
  for (const { text, range } of candidates(parseMarkdown(passage), passage)) {
    const words = contentWords(text)
    const shared = [...wanted].filter((word) => words.has(word)).length
    if (shared > best.shared) best = { shared, range }
  }
  return best.shared >= 2 && best.shared / wanted.size >= 0.3 ? best.range : null
}
