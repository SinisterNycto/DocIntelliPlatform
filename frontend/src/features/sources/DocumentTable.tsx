import { useQueryClient, type UseQueryResult } from '@tanstack/react-query'
import { Trash2 } from 'lucide-react'
import { useRef, useState } from 'react'
import { useApi, type Schema } from '@/api/client'
import { unwrap } from '@/api/errors'
import { Announcement, errorMessage, type Message } from '@/ui/Announcement'
import { Button } from '@/ui/Button'
import { cn } from '@/ui/cn'
import { ConfirmDialog } from '@/ui/ConfirmDialog'
import { EmptyState } from '@/ui/EmptyState'
import { LoadFailure, LoadingRows, StaleNote } from '@/ui/ListState'
import { shortLabel, wholeLabel } from '@/ui/shortLabel'
import { useConfirmDelete } from '@/ui/useConfirmDelete'
import { statusText } from './status'

type Doc = Schema['DocumentOut']

const KIND: Record<Doc['kind'], string> = { upload: 'Upload', url: 'Web page', git: 'Git file' }

// A Git file's path says more than its title; a page's title says more than its address.
const documentName = (doc: Doc) => (doc.kind === 'url' && doc.title) || doc.filename

function DocumentRow({ doc, onDelete }: { doc: Doc; onDelete: () => void }) {
  const name = documentName(doc)
  const url = doc.url && /^https?:\/\//i.test(doc.url) ? doc.url : null
  return (
    <tr className="border-b align-top">
      <td className="py-2.5 pr-3 wrap-anywhere">
        {url ? (
          <a
            href={url}
            title={wholeLabel(name)}
            target="_blank"
            rel="noreferrer noopener"
            className="text-blue underline pointer-coarse:-my-3 pointer-coarse:inline-block pointer-coarse:py-3"
          >
            {shortLabel(name)}
          </a>
        ) : (
          <span title={wholeLabel(name)}>{shortLabel(name)}</span>
        )}
        <span className="block text-xs text-muted">{KIND[doc.kind]}</span>
      </td>
      <td className="w-28 py-2.5 pr-3 sm:w-56">
        <span className={cn(doc.status === 'failed' && 'font-semibold text-danger')}>
          {statusText(doc)}
        </span>
        {doc.error && (
          <span className="block text-xs wrap-anywhere text-danger">{doc.error.message}</span>
        )}
      </td>
      <td className="hidden w-24 py-2.5 pr-3 text-right sm:table-cell">{doc.chunk_count}</td>
      <td className="w-10 py-1 text-right pointer-coarse:w-11">
        <Button
          type="button"
          variant="quiet"
          aria-label={`Delete ${name}`}
          disabled={doc.status === 'deleting'}
          onClick={onDelete}
          className="w-10 px-0 text-muted pointer-coarse:w-11"
        >
          <Trash2 aria-hidden="true" className="size-4" />
        </Button>
      </td>
    </tr>
  )
}

export type DocumentTableProps = {
  projectId: string
  query: UseQueryResult<Doc[]>
}

/** Every document of the project, from sources and uploads, with its progress. */
export function DocumentTable({ projectId, query }: DocumentTableProps) {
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
    <section className="mt-10">
      <h2 ref={headingRef} tabIndex={-1} className="text-lg font-semibold">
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
          <div className="-mx-1 overflow-x-auto px-1 py-1">
            <table className="w-full border-t-2 border-ink text-sm">
              <caption className="sr-only">Documents</caption>
              <thead className="text-left text-muted">
                <tr className="border-b">
                  <th scope="col" className="py-2 pr-3 font-semibold">
                    Document
                  </th>
                  <th scope="col" className="py-2 pr-3 font-semibold">
                    Status
                  </th>
                  <th
                    scope="col"
                    className="hidden py-2 pr-3 text-right font-semibold sm:table-cell"
                  >
                    Passages
                  </th>
                  <th scope="col">
                    <span className="sr-only">Actions</span>
                  </th>
                </tr>
              </thead>
              <tbody>
                {query.data.map((doc) => (
                  <DocumentRow key={doc.id} doc={doc} onDelete={() => removal.ask(doc)} />
                ))}
              </tbody>
            </table>
          </div>
        ) : (
          <EmptyState title="No documents yet">
            Add a source or upload a file. Each document appears here as it is read.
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
