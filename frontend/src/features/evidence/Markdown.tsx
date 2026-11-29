// The one renderer for markdown that came from the API: answers and passages.
import ReactMarkdown, { type Components, type Options } from 'react-markdown'
import rehypeSanitize, { defaultSchema } from 'rehype-sanitize'
import remarkGfm from 'remark-gfm'
import { cn } from '@/ui/cn'
import { remarkLiteralHtml } from './remarkPassage'

const schema = {
  ...defaultSchema,
  tagNames: [...(defaultSchema.tagNames ?? []), 'mark'],
  attributes: {
    ...defaultSchema.attributes,
    span: [...(defaultSchema.attributes?.span ?? []), 'dataExhibit', 'dataOpens'],
  },
}

const shared: Components = {
  // Only absolute web and mail links: a relative one from a document would lead
  // somewhere inside this app.
  a: ({ href, children }) =>
    /^(https?:|mailto:)/i.test(href ?? '') ? (
      <a href={href} target="_blank" rel="noreferrer noopener">
        {children}
      </a>
    ) : (
      <span>{children}</span>
    ),
  // Never fetched: a remote image would tell its host what is being read.
  img: ({ alt }) => (alt ? <span className="text-muted">[image: {alt}]</span> : null),
  pre: ({ children }) => <pre tabIndex={0}>{children}</pre>,
  table: ({ children }) => (
    <div className="markdown-table" role="region" aria-label="Table" tabIndex={0}>
      <table>{children}</table>
    </div>
  ),
  // The page's own headings stay above those inside quoted text.
  h1: 'h3',
  h2: 'h4',
  h3: 'h5',
  h4: 'h6',
  h5: 'h6',
}

export type MarkdownProps = {
  source: string
  plugins?: NonNullable<Options['remarkPlugins']>
  components?: Components
  className?: string
}

export function Markdown({ source, plugins = [], components, className }: MarkdownProps) {
  return (
    <div className={cn('markdown', className)}>
      <ReactMarkdown
        remarkPlugins={[remarkGfm, ...plugins, remarkLiteralHtml]}
        rehypePlugins={[[rehypeSanitize, schema]]}
        components={{ ...shared, ...components }}
      >
        {source}
      </ReactMarkdown>
    </div>
  )
}
