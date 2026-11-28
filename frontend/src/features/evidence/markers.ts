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
const exhibitRef = (n: number): PhrasingContent => ({
  type: 'emphasis',
  data: { hName: 'span', hProperties: { dataExhibit: n } },
  children: [],
})

/**
 * Remark plugin: each cited number in prose becomes a span with `data-exhibit`. Numbers
 * without a citation stay as written. Link text is left alone (no button in a link).
 */
export function remarkExhibitMarkers({ numbers }: { numbers: ReadonlySet<number> }) {
  const replace = (segment: Segment): PhrasingContent[] => {
    if (typeof segment === 'string') return segment ? [{ type: 'text', value: segment }] : []
    const written = (value: string): PhrasingContent => ({ type: 'text', value: `[${value}]` })
    if (!segment.numbers.some((n) => numbers.has(n))) return [written(segment.inner)]
    const digits = segment.inner.split(',')
    return segment.numbers.map((n, i) =>
      numbers.has(n) ? exhibitRef(n) : written(digits[i].trim()),
    )
  }
  const visit = (node: Nodes) => {
    if (!('children' in node) || node.type === 'link' || node.type === 'linkReference') return
    ;(node as Parent).children = (node.children as PhrasingContent[]).flatMap((child) => {
      if (child.type === 'text') return splitMarkers(child.value).flatMap(replace)
      visit(child)
      return [child]
    })
  }
  return (tree: Root) => visit(tree)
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

/**
 * The sentence of `answer` that carries marker `n`, without markers; for a marker that
 * stands alone, the sentence before it. Empty when there is no such marker.
 */
export function claimBefore(answer: string, n: number): string {
  let previous = ''
  for (const { text, markers } of proseBlocks(answerParser.parse(answer), answer)) {
    const sentences = sentenceRanges(text)
    const marker = markers.find((m) => m.numbers.includes(n))
    if (marker) {
      // A marker after the full stop belongs to the sentence it follows.
      const sentence = sentences.findLast((s) => s.start < marker.at) ?? sentences[0]
      return sentence ? tidy(text.slice(sentence.start, sentence.end)) : previous
    }
    const last = sentences.at(-1)
    if (last) previous = tidy(text.slice(last.start, last.end))
  }
  return ''
}
