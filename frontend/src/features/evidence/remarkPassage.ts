// Remark plugins for rendering quoted and answered markdown.
import type { Nodes, Parent, PhrasingContent, Root, RootContent } from 'mdast'
import { isComment, leaves, type Range } from './text'

const FLOW_PARENTS = ['root', 'blockquote', 'listItem', 'footnoteDefinition']

/**
 * Raw HTML is shown as written, never parsed: a passage that says `Bearer <token>` must
 * keep saying it. Comments are dropped.
 */
export function remarkLiteralHtml() {
  const visit = (node: Parent & Nodes) => {
    node.children = node.children.flatMap((child): RootContent[] => {
      if (child.type === 'html') {
        if (isComment(child.value)) return []
        const type = FLOW_PARENTS.includes(node.type) ? 'code' : 'text'
        return [{ type, value: child.value }]
      }
      if ('children' in child) visit(child)
      return [child as RootContent]
    })
  }
  return (tree: Root) => visit(tree)
}

const highlight = (child: PhrasingContent): PhrasingContent => ({
  type: 'emphasis',
  data: { hName: 'mark' },
  children: [child],
})

// The one paragraph or heading that holds the whole range, if there is one.
function blockHolding(node: Nodes, { start, end }: Range): Nodes | null {
  if (node.type === 'paragraph' || node.type === 'heading') {
    const from = node.position?.start.offset ?? Infinity
    const to = node.position?.end.offset ?? -Infinity
    return from <= start && end <= to ? node : null
  }
  if (!('children' in node)) return null
  for (const child of node.children) {
    const block = blockHolding(child, { start, end })
    if (block) return block
  }
  return null
}

/**
 * Wraps the source range in `<mark>`, splitting text where it starts and ends. A range
 * that crosses a block boundary marks nothing.
 */
export function remarkMarkRange({ range }: { range: Range | null }) {
  return (tree: Root, file: { value: unknown }) => {
    const block = range && blockHolding(tree, range)
    if (!range || !block) return
    const inRange = (offset: number) => offset >= range.start && offset < range.end
    const offsets = new Map(
      leaves(block, String(file.value)).map((leaf) => [leaf.node, leaf.offsets]),
    )

    const split = (node: Nodes) => {
      if (!('children' in node)) return
      ;(node as Parent).children = (node.children as PhrasingContent[]).flatMap((child) => {
        split(child)
        const at = offsets.get(child)
        if (!at?.some(inRange)) return [child]
        if (child.type !== 'text') return [highlight(child)]
        const first = at.findIndex(inRange)
        const last = at.findLastIndex(inRange) + 1
        const piece = (from: number, to: number): PhrasingContent[] =>
          to > from ? [{ type: 'text', value: child.value.slice(from, to) }] : []
        return [
          ...piece(0, first),
          highlight({ type: 'text', value: child.value.slice(first, last) }),
          ...piece(last, child.value.length),
        ]
      })
    }
    split(block)
  }
}
