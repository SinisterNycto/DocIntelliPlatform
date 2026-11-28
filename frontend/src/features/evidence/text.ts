// Markdown helpers shared by the exhibit markers, the closest sentence and its mark.
import type { Nodes, Root } from 'mdast'
import remarkGfm from 'remark-gfm'
import remarkParse from 'remark-parse'
import { unified } from 'unified'

export type Range = { start: number; end: number }

const processor = unified().use(remarkParse).use(remarkGfm)

export const parseMarkdown = (source: string): Root => processor.parse(source)

export const isComment = (html: string) => /^\s*<!--[\s\S]*?-->\s*$/.test(html)

/** A run of rendered text; `offsets[i]` is where `text[i]` sits in the markdown source. */
export type Leaf = { node: Nodes; text: string; offsets: number[] }

// The parsed value is the source minus escapes, entity names and line prefixes, so
// each character is looked for after the one before it.
function align(text: string, source: string, from: number, to: number): number[] {
  let next = from
  return Array.from({ length: text.length }, (_, i) => {
    const found = source.indexOf(text[i], next)
    if (found === -1 || found >= to) return Math.min(next, to - 1)
    next = found + 1
    return found
  })
}

/** The text a block shows, leaf by leaf, in order. Comments are not shown. */
export function leaves(block: Nodes, source: string): Leaf[] {
  const found: Leaf[] = []
  const end = block.position?.end.offset ?? source.length
  let cursor = block.position?.start.offset ?? 0
  const walk = (node: Nodes) => {
    if ('children' in node) {
      node.children.forEach(walk)
      return
    }
    let text = ''
    if (node.type === 'text' || node.type === 'inlineCode') text = node.value
    else if (node.type === 'html') text = isComment(node.value) ? '' : node.value
    else if (node.type === 'image') text = node.alt ?? ''
    else if (node.type === 'break') text = ' '
    if (!text) return
    // Some nodes made by GFM autolinks carry no position: carry on from the cursor.
    const from = node.position?.start.offset ?? cursor
    const offsets = align(text, source, from, node.position?.end.offset ?? end)
    cursor = offsets[offsets.length - 1] + 1
    found.push({ node, text, offsets })
  }
  walk(block)
  return found
}

const ABBREVIATIONS = new Set(['e.g', 'i.e', 'vs', 'cf', 'mr', 'mrs', 'ms', 'dr', 'fig', 'approx'])

function endsAbbreviation(before: string, after: string): boolean {
  const word = /(?:^|[\s("'[])([\p{L}.]+)$/u.exec(before)?.[1]
  if (!word) return false
  // An initial, as in "R. Fielding".
  if (/^\p{Lu}$/u.test(word)) return true
  const lower = word.toLowerCase()
  if (lower === 'etc') return /^\s*\p{Ll}/u.test(after)
  if (['p', 'pp', 'no', 'sec'].includes(lower)) return /^\s*\d/.test(after)
  return ABBREVIATIONS.has(lower)
}

/**
 * The sentences of one block. A sentence ends at . ! or ? followed by space, so
 * "15.3.5" is whole; a lowercase next word still starts one ("httpx").
 */
export function sentenceRanges(text: string): Range[] {
  const ranges: Range[] = []
  let start = 0
  const push = (end: number) => {
    const piece = text.slice(start, end)
    const trimmed = piece.trim()
    if (trimmed) {
      const from = start + piece.indexOf(trimmed)
      ranges.push({ start: from, end: from + trimmed.length })
    }
    start = end
  }
  for (const match of text.matchAll(/[.!?]+["'”’)\]]*(?=\s|$)/g)) {
    const end = match.index + match[0].length
    if (match[0] === '.' && endsAbbreviation(text.slice(0, match.index), text.slice(end))) continue
    push(end)
  }
  push(text.length)
  return ranges
}
