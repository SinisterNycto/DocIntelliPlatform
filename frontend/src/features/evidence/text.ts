// Markdown helpers shared by the exhibit markers, the closest sentence and its mark.
import { decodeNamedCharacterReference } from 'decode-named-character-reference'
import type { Nodes, Root } from 'mdast'
import remarkGfm from 'remark-gfm'
import remarkParse from 'remark-parse'
import { unified } from 'unified'

export type Range = { start: number; end: number }

const processor = unified().use(remarkParse).use(remarkGfm)

export const parseMarkdown = (source: string): Root => processor.parse(source)

/** True when the HTML is comments and space only: text between two comments is not one. */
export function isComment(html: string): boolean {
  let rest = html.trim()
  if (!rest) return false
  while (rest.startsWith('<!--')) {
    // From 2, because "<!-->" is a whole comment.
    const close = rest.indexOf('-->', 2)
    if (close === -1) return false
    rest = rest.slice(close + 3).trimStart()
  }
  return rest === ''
}

/**
 * A run of rendered text; `text[i]` comes from `source.slice(offsets[i], ends[i])`, which
 * is longer than one character for a reference such as `&lt;` or an escape.
 */
export type Leaf = { node: Nodes; text: string; offsets: number[]; ends: number[] }

const REFERENCE = /&(?:#(\d{1,7})|#[xX]([\da-fA-F]{1,6})|([\da-zA-Z]{1,31}));/y
const PUNCTUATION = /^[!-/:-@[-`{-~]$/
// What markdown drops between the characters of a run: indent, quote marks, backticks.
const SYNTAX = /[\s\\>`]/

// The escape or character reference that starts at `at`, and what it stands for.
function decodeAt(source: string, at: number): { value: string; length: number } | null {
  if (source[at] === '\\' && PUNCTUATION.test(source[at + 1] ?? '')) {
    return { value: source[at + 1], length: 2 }
  }
  REFERENCE.lastIndex = at
  const match = REFERENCE.exec(source)
  if (!match) return null
  const [raw, decimal, hex, name] = match
  let value: string | false
  if (name) value = decodeNamedCharacterReference(name)
  else {
    const code = decimal ? Number(decimal) : parseInt(hex, 16)
    value = code > 0 && code <= 0x10ffff ? String.fromCodePoint(code) : '\ufffd'
  }
  return value === false ? null : { value, length: raw.length }
}

// Walks the parsed value and its source together, never past `to`. Only syntax is
// skipped, so one odd character cannot send the rest of the run far ahead.
function align(
  text: string,
  source: string,
  from: number,
  to: number,
  decodes: boolean,
): Pick<Leaf, 'offsets' | 'ends'> {
  const offsets: number[] = []
  const ends: number[] = []
  let at = from
  const take = (characters: number, length: number) => {
    for (let k = 0; k < characters; k++) {
      offsets.push(at)
      ends.push(at + length)
    }
    at += length
  }
  while (offsets.length < text.length && at < to) {
    const decoded = decodes ? decodeAt(source, at) : null
    if (decoded && text.startsWith(decoded.value, offsets.length)) {
      take(decoded.value.length, decoded.length)
    } else if (source[at] === text[offsets.length]) take(1, 1)
    else if (SYNTAX.test(source[at])) at++
    // Shown differently from how it is written (NUL): one character for one.
    else take(1, 1)
  }
  while (offsets.length < text.length) {
    offsets.push(to - 1)
    ends.push(to)
  }
  return { offsets, ends }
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
    // Some nodes made by GFM autolinks carry no position: find them after the last one.
    let from = node.position?.start.offset
    if (from === undefined) from = cursor + Math.max(0, source.slice(cursor, end).indexOf(text))
    const to = node.position?.end.offset ?? end
    const spans =
      node.type === 'image'
        ? // Alt text is never marked: the whole image stands for it.
          { offsets: Array(text.length).fill(from), ends: Array(text.length).fill(to) }
        : align(text, source, from, to, node.type === 'text')
    cursor = spans.ends[spans.ends.length - 1]
    found.push({ node, text, ...spans })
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
  // The lookbehind starts each run of stops once; without it a long run is quadratic.
  for (const match of text.matchAll(/(?<![.!?])[.!?]+["'”’)\]]*(?=\s|$)/g)) {
    const end = match.index + match[0].length
    // Only the few characters before the stop can be an abbreviation.
    const before = text.slice(Math.max(0, match.index - 16), match.index)
    if (match[0] === '.' && endsAbbreviation(before, text.slice(end))) continue
    push(end)
  }
  push(text.length)
  return ranges
}
