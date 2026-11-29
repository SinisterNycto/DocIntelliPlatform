// Inline `[n]` markers, read the way backend/app/rag/citations.py reads them: `[n]` or
// `[n, m]`, not glued to a word, never inside code.
import type { Nodes, Parent, PhrasingContent, Root } from 'mdast'
import remarkGfm from 'remark-gfm'
import remarkParse from 'remark-parse'
import { unified, type Processor } from 'unified'
import { leaves, sentenceRanges } from './text'

const MARKER = /(?<![\p{L}\p{N}_])\[(\d+(?:\s*,\s*\d+)*)\]/gu

// `inner` is what stood between the brackets, as written.
type Segment = string | { inner: string; numbers: number[] }

function splitMarkers(text: string): Segment[] {
  // split() with one capture group alternates text and the captured numbers.
  return text
    .split(MARKER)
    .map((part, i) => (i % 2 ? { inner: part, numbers: part.split(',').map(Number) } : part))
}

// An empty span that the renderer turns into the button.
const exhibitRef = (n: number, opens: boolean): PhrasingContent => ({
  type: 'emphasis',
  data: {
    hName: 'span',
    hProperties: { dataExhibit: n, ...(opens && { dataOpens: 'true' }) },
  },
  children: [],
})

const textOf = (node: Nodes): string =>
  'children' in node ? node.children.map(textOf).join('') : 'value' in node ? node.value : ' '

const startsSentence = (before: string) =>
  sentenceRanges(`${before}x`).at(-1)?.start === before.length

// A word, past any markers beside this one.
const WORD_NEXT = /^(?:\s|\[\d+(?:\s*,\s*\d+)*\])*\p{L}/u
const SMALL_NEXT = /^(?:\s|\[\d+(?:\s*,\s*\d+)*\])*\p{Ll}/u

/**
 * Whether a marker is the first thing its sentence says: "[1] states that". After an
 * earlier sentence only a small letter tells, since "It does. [1] It also" cites the first.
 */
function opensSentence(before: string, after: string): boolean {
  if (!startsSentence(before)) return false
  return (before.trim() ? SMALL_NEXT : WORD_NEXT).test(after)
}

/**
 * Remark plugin: each cited number in prose becomes a span with `data-exhibit`, and
 * `data-opens` when it starts its sentence. Numbers without a citation stay as written.
 * Link text is left alone (no button in a link).
 */
export function remarkExhibitMarkers({ numbers }: { numbers: ReadonlySet<number> }) {
  // `before` is the block's text so far, without markers; `after` is what follows `node`.
  const read = (node: Extract<Nodes, { type: 'text' }>, before: string, after: string) => {
    const segments = splitMarkers(node.value)
    const written = segments.map((s) => (typeof s === 'string' ? s : `[${s.inner}]`))
    const replaced = segments.flatMap((segment, i): PhrasingContent[] => {
      if (typeof segment === 'string') {
        before += segment
        return segment ? [{ type: 'text', value: segment }] : []
      }
      const asWritten = (value: string): PhrasingContent => ({ type: 'text', value: `[${value}]` })
      if (!segment.numbers.some((n) => numbers.has(n))) return [asWritten(segment.inner)]
      const opens = opensSentence(before, written.slice(i + 1).join('') + after)
      const digits = segment.inner.split(',')
      return segment.numbers.map((n, j) =>
        numbers.has(n) ? exhibitRef(n, opens) : asWritten(digits[j].trim()),
      )
    })
    return { replaced, before }
  }

  const visit = (node: Nodes, before: string, after: string): string => {
    if (node.type === 'paragraph' || node.type === 'heading' || node.type === 'tableCell') {
      before = ''
      after = ''
    }
    if (!('children' in node) || node.type === 'link' || node.type === 'linkReference') {
      return before + textOf(node)
    }
    const children = node.children as PhrasingContent[]
    ;(node as Parent).children = children.flatMap((child, i) => {
      const following = children.slice(i + 1).map(textOf).join('') + after
      if (child.type !== 'text') {
        before = visit(child, before, following)
        return [child]
      }
      const result = read(child, before, following)
      before = result.before
      return result.replaced
    })
    return before
  }
  return (tree: Root) => void visit(tree, '', '')
}

/** Remark plugin: "[1]: ..." is prose, as the backend reads it, not a link definition. */
export function remarkNoDefinitions(this: Processor) {
  const data = this.data()
  data.micromarkExtensions = [
    ...(data.micromarkExtensions ?? []),
    { disable: { null: ['definition'] } },
  ]
}

// The same reading of an answer as the one AnswerText renders.
const answerParser = unified().use(remarkParse).use(remarkGfm).use(remarkNoDefinitions)

type ProseBlock = { text: string; markers: { at: number; numbers: number[] }[] }

// A block's text without its markers, and where each marker was.
function readBlock(nodes: Nodes[], source: string): ProseBlock {
  const block: ProseBlock = { text: '', markers: [] }
  for (const { node, text } of nodes.flatMap((n) => [
    ...leaves(n, source),
    { node: n, text: ' ' },
  ])) {
    for (const segment of node.type === 'text' ? splitMarkers(text) : [text]) {
      if (typeof segment === 'string') block.text += segment
      else {
        block.text = block.text.trimEnd()
        block.markers.push({ at: block.text.length, numbers: segment.numbers })
      }
    }
  }
  return block
}

function proseBlocks(node: Nodes, source: string): ProseBlock[] {
  if (node.type === 'paragraph' || node.type === 'heading') return [readBlock([node], source)]
  if (node.type === 'tableRow') return [readBlock(node.children, source)]
  return 'children' in node ? node.children.flatMap((child) => proseBlocks(child, source)) : []
}

const tidy = (text: string) => text.replace(/\s+/g, ' ').trim()

// Punctuation left between markers ("[2], [3]") is not a sentence.
const SAYS_SOMETHING = /[\p{L}\p{N}]/u

/**
 * The sentence of `answer` that carries marker `n`, without markers; for a marker that
 * stands alone, the sentence before it, or the one after markers that lead the answer.
 * Empty when there is no such marker or sentence.
 */
export function claimBefore(answer: string, n: number): string {
  let previous = ''
  // The marker was seen, with nothing said before it.
  let leads = false
  for (const { text, markers } of proseBlocks(answerParser.parse(answer), answer)) {
    const sentences = sentenceRanges(text).filter((s) =>
      SAYS_SOMETHING.test(text.slice(s.start, s.end)),
    )
    const said = (s: { start: number; end: number }) => tidy(text.slice(s.start, s.end))
    if (leads) {
      if (sentences[0]) return said(sentences[0])
      continue
    }
    const marker = markers.find((m) => m.numbers.includes(n))
    if (marker) {
      // A marker after the full stop belongs to the sentence it follows.
      const sentence = sentences.findLast((s) => s.start < marker.at) ?? sentences[0]
      if (sentence) return said(sentence)
      if (previous) return previous
      leads = true
      continue
    }
    const last = sentences.at(-1)
    if (last) previous = said(last)
  }
  return ''
}
