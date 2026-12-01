import { useQueryClient, type UseQueryResult } from '@tanstack/react-query'
import { FileText, GitBranch, Globe, Trash2 } from 'lucide-react'
import { useRef, useState } from 'react'
import { useApi, type Schema } from '@/api/client'
import { unwrap } from '@/api/errors'
import { Announcement, errorMessage, type Message } from '@/ui/Announcement'
import { Button } from '@/ui/Button'
import { ConfirmDialog } from '@/ui/ConfirmDialog'
import { EmptyState } from '@/ui/EmptyState'
import { LoadFailure, LoadingRows, StaleNote } from '@/ui/ListState'
import { shortLabel, wholeLabel } from '@/ui/shortLabel'
import { ProgressBar, StatusPill } from '@/ui/StatusPill'
import { useConfirmDelete } from '@/ui/useConfirmDelete'
import { documentTone, statusText } from './status'

type Doc = Schema['DocumentOut']

const KIND: Record<Doc['kind'], string> = {
  upload: 'Uploaded file',
  url: 'Web page',
  git: 'Git file',
}
const ICON = { upload: FileText, url: Globe, git: GitBranch }

// A Git file's path says more than its title; a page's title says more than its address.
const documentName = (doc: Doc) => (doc.kind === 'url' && doc.title) || doc.filename

function DocumentRow({
  doc,
  canManage,
  onDelete,
}: {
  doc: Doc
  canManage: boolean
  onDelete: () => void
}) {
  const name = documentName(doc)
  const url = doc.url && /^https?:\/\//i.test(doc.url) ? doc.url : null
  const Icon = ICON[doc.kind]
  const { done, total } = doc.progress
  const counting = !['ready', 'failed', 'deleting'].includes(doc.status) && total > 0
  const passages = doc.chunk_count ?? 0
  return (
    <tr className="border-t border-faint first:border-t-0">
      <td className="py-3.5 pr-3 pl-4 sm:pl-4.5">
        <div className="flex items-center gap-4">
          <div
            aria-hidden="true"
            className="hidden size-10 shrink-0 place-items-center rounded-[11px] bg-wash text-blue @md:grid"
          >
            <Icon className="size-[1.125rem]" />
          </div>
          <div className="min-w-0 wrap-anywhere">
            {url ? (
              <a
                href={url}
                title={wholeLabel(name)}
                target="_blank"
                rel="noreferrer noopener"
                className="font-bold text-blue hover:underline pointer-coarse:-my-3 pointer-coarse:inline-block pointer-coarse:py-3"
              >
                {shortLabel(name)}
              </a>
            ) : (
              <span className="font-bold" title={wholeLabel(name)}>
                {shortLabel(name)}
              </span>
            )}
            <span className="block text-[0.78rem] text-muted">{KIND[doc.kind]}</span>
          </div>
        </div>
      </td>
      <td className="w-32 py-3.5 pr-3 @2xl:w-48">
        <StatusPill tone={documentTone(doc.status)}>{statusText(doc)}</StatusPill>
        {counting && <ProgressBar label={`Progress of ${name}`} done={done} total={total} />}
        {doc.error && (
          <span className="mt-1 block text-[0.78rem] wrap-anywhere text-danger">
            {doc.error.message}
          </span>
        )}
      </td>
      <td className="hidden w-28 py-3.5 pr-3 text-[0.78rem] text-muted @2xl:table-cell">
        {passages > 0 && `${passages} ${passages === 1 ? 'passage' : 'passages'}`}
      </td>
      {canManage && (
        <td className="w-13 py-2 pr-2.5 text-right pointer-coarse:w-14">
          <Button
            type="button"
            variant="quiet"
            aria-label={`Delete ${name}`}
            disabled={doc.status === 'deleting'}
            onClick={onDelete}
            className="w-9 px-0 text-muted enabled:hover:text-danger pointer-coarse:w-11"
          >
            <Trash2 aria-hidden="true" className="size-4" />
          </Button>
        </td>
      )}
    </tr>
  )
}

export type DocumentTableProps = {
  projectId: string
  query: UseQueryResult<Doc[]>
  /** Members read the list; they cannot delete. */
  canManage: boolean
}

/** Every document of the project, from sources and uploads, with its progress. */
export function DocumentTable({ projectId, query, canManage }: DocumentTableProps) {
  const api = useApi()
  const client = useQueryClient()
  const headingRef = useRef<HTMLHeadingElement>(null)
  const [message, setMessage] = useState<Message | null>(null)

  const removal = useConfirmDelete<Doc>({
    remove: async (doc) => {
      setMessage(null)
      await unwrap(
        api.DELETE('/api/documents/{document_id}', { params: { path: { document_id: doc.id } } }),
      )
    },
    onDeleted: (doc) => {
      // It stays listed until the worker has removed its data.
      client.setQueryData<Doc[]>(['documents', projectId], (list) =>
        list?.map((item) => (item.id === doc.id ? { ...item, status: 'deleting' } : item)),
      )
      void client.invalidateQueries({ queryKey: ['documents', projectId] })
      void client.invalidateQueries({ queryKey: ['sources', projectId] })
      setMessage({ tone: 'info', title: `Deleting ${documentName(doc)}` })
    },
    onLateError: (doc, error) =>
      setMessage(errorMessage(error, `Couldn't delete ${documentName(doc)}`)),
    returnFocus: headingRef,
  })
  const target = removal.target

  return (
    <section>
      <h2 ref={headingRef} tabIndex={-1} className="text-base font-extrabold">
        Documents
      </h2>
      <Announcement message={message} />
      <div className="mt-3">
        <StaleNote stale={query.isError && query.data !== undefined} />
        {query.isPending ? (
          <LoadingRows label="Loading documents" />
        ) : !query.data ? (
          <LoadFailure
            error={query.error}
            retrying={query.isFetching}
            onRetry={() => void query.refetch()}
          />
        ) : query.data.length ? (
          <div className="card @container overflow-x-auto">
            <table className="w-full">
              <caption className="sr-only">Documents</caption>
              {/* Read out, not drawn: each row says what its cells are. */}
              <thead className="sr-only">
                <tr>
                  <th scope="col">Document</th>
                  <th scope="col">Status</th>
                  <th scope="col" className="hidden @2xl:table-cell">
                    Passages
                  </th>
                  {canManage && <th scope="col">Actions</th>}
                </tr>
              </thead>
              <tbody>
                {query.data.map((doc) => (
                  <DocumentRow
                    key={doc.id}
                    doc={doc}
                    canManage={canManage}
                    onDelete={() => removal.ask(doc)}
                  />
                ))}
              </tbody>
            </table>
          </div>
        ) : (
          <EmptyState title="No documents yet">
            {canManage
              ? 'Add a source or upload a file. Each document appears here as it is read.'
              : 'Each document appears here as it is read.'}
          </EmptyState>
        )}
      </div>

      <ConfirmDialog
        open={target !== null}
        title={`Delete ${target ? documentName(target) : ''}?`}
        confirmLabel="Delete document"
        busy={removal.busy}
        error={removal.error}
        onConfirm={() => void removal.confirm()}
        onClose={removal.close}
      >
        <p>
          Answers will no longer use this document.
          {target?.source_id && ' A later sync of its source can bring it back.'}
        </p>
      </ConfirmDialog>
    </section>
  )
}
