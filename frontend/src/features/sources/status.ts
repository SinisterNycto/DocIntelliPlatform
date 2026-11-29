// What a source or document is doing, in words. The workspace rail uses these too.
import type { Schema } from '@/api/client'
import { shortLabel } from '@/ui/shortLabel'

type Source = Schema['SourceOut']
type Doc = Schema['DocumentOut']

export const STATUS_LABEL: Record<Doc['status'], string> = {
  queued: 'Queued',
  fetching: 'Fetching',
  parsing: 'Parsing',
  embedding: 'Embedding',
  indexing: 'Indexing',
  ready: 'Ready',
  failed: 'Failed',
  deleting: 'Deleting',
}

const finished = (status: Doc['status']) => status === 'ready' || status === 'failed'

/** Whether anything is still going to change by itself, so the lists need polling. */
export function isWorking(sources: Source[], documents: Doc[]): boolean {
  return (
    documents.some((doc) => !finished(doc.status)) ||
    sources.some(
      ({ sync, documents: counts }) =>
        sync.status === 'queued' || sync.status === 'running' || counts.working > 0,
    )
  )
}

/** "Embedding 14 of 22" while there is something to count, else the label. */
export function statusText({ status, progress }: Doc): string {
  const counting = !finished(status) && status !== 'deleting' && progress.total > 0
  return counting
    ? `${STATUS_LABEL[status]} ${progress.done} of ${progress.total}`
    : STATUS_LABEL[status]
}

export function syncStatusText({ sync }: Source): string {
  if (sync.status === 'queued') return 'Queued'
  if (sync.status === 'running') return 'Syncing'
  if (sync.status === 'failed') return 'Failed'
  return sync.last_synced_at ? 'Synced' : 'Not synced yet'
}

const SYNC_ERRORS: Record<string, string> = {
  removal_skipped:
    'Nothing was removed. The last sync looked incomplete, or would have removed more than half of the documents.',
  no_documents: 'No documents were found. Check the address, path prefix or folders.',
  partial_discovery: 'Some documents may be missing: part of the source could not be read.',
  transient: 'The source or a service kept failing. Try “Sync now” later.',
  robots_unavailable: "The site's robots.txt could not be read, so nothing was crawled.",
  stuck: 'The sync stopped responding. Try “Sync now”.',
  enqueue_failed: 'The sync could not be started. Try “Sync now”.',
  internal: 'Something went wrong while syncing. Try “Sync now”.',
}

/** A `sync.error` in plain words; a code without its own words keeps the server's. */
export function syncErrorText(code: string, message: string): string {
  return Object.hasOwn(SYNC_ERRORS, code) ? SYNC_ERRORS[code] : message
}

/** A source's name: its address, with the ref of a Git source that names one. */
export function sourceName({ config }: Source): string {
  const address = config.url.replace(/^https?:\/\//i, '').replace(/\/$/, '')
  return config.type === 'git' && config.ref !== 'HEAD' ? `${address}@${config.ref}` : address
}

/**
 * What a list shows for a source, with the `title` that keeps the whole address. A single page
 * is known by the end of its address; a sitemap or a repository keeps its host.
 */
export function listedSource(source: Source): { name: string; title: string | undefined } {
  const name = sourceName(source)
  const { type, url } = source.config
  const short = type === 'url' ? shortLabel(url) : url
  return short === url ? { name, title: undefined } : { name: short, title: url }
}
