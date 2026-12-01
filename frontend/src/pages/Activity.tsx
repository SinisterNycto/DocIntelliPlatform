import { useMemberNames } from '@/auth/provider'
import { useAudit, useWorkspace } from '@/api/queries'
import type { Schema } from '@/api/client'
import { AppShell } from '@/ui/AppShell'
import { Button } from '@/ui/Button'
import { EmptyState } from '@/ui/EmptyState'
import { formatDateTime } from '@/ui/formatDate'
import { LoadFailure, LoadingRows } from '@/ui/ListState'
import { Notice } from '@/ui/Notice'
import { PageHeader } from '@/ui/PageHeader'
import { describeError } from '@/api/errors'
import { useTitle } from '@/ui/useTitle'

type Entry = Schema['AuditEntryOut']

// What each recorded action reads as: "<who> <this> <what it was done to>".
const WHAT: Record<string, string> = {
  'project.create': 'created the project',
  'project.delete': 'deleted the project',
  'source.create': 'added the source',
  'source.update': 'changed the source',
  'source.sync': 'synced the source',
  'source.delete': 'deleted the source',
  'document.upload': 'uploaded the file',
  'document.delete': 'deleted the file',
  'token.create': 'created the token',
  'token.revoke': 'revoked the token',
}

function Row({ entry, who }: { entry: Entry; who: string }) {
  // An action this page does not know yet is still shown, in the words it was recorded with.
  const what = WHAT[entry.action] ?? `did ${entry.action} to`
  return (
    <li className="flex flex-col gap-0.5 border-t border-faint px-4 py-3.5 first:border-t-0 sm:flex-row sm:items-baseline sm:justify-between sm:gap-x-6 sm:px-4.5">
      <p className="min-w-0 flex-1 wrap-anywhere">
        <span className="font-bold">{who}</span> {what} {entry.label}
      </p>
      <time dateTime={entry.at} className="shrink-0 text-[0.78rem] text-muted tabular-nums">
        {formatDateTime(entry.at)}
      </time>
    </li>
  )
}

export default function Activity() {
  useTitle('Activity')
  const workspace = useWorkspace()
  const nameOf = useMemberNames()
  // Only what the API says. A member never sends the request.
  const canSee = workspace.data?.can_manage === true
  const isMember = workspace.data !== undefined && !workspace.data.can_manage
  const audit = useAudit(canSee)

  return (
    <AppShell current="activity">
      <main className="px-4 py-5 sm:px-9 sm:py-6">
        <PageHeader
          title="Activity"
          subtitle={
            workspace.data?.org_id
              ? 'What people in this workspace created, changed and deleted.'
              : 'What you created, changed and deleted.'
          }
        />
        <div className="mt-6 max-w-[65.5rem]">
          {isMember ? (
            <Notice tone="info" title="Only admins can see activity">
              Ask an admin of this workspace if you need to know who changed something.
            </Notice>
          ) : workspace.isError ? (
            <LoadFailure
              error={workspace.error}
              retrying={workspace.isFetching}
              onRetry={() => void workspace.refetch()}
            />
          ) : !canSee || audit.isPending ? (
            <LoadingRows label="Loading activity" />
          ) : !audit.data ? (
            <LoadFailure
              error={audit.error}
              retrying={audit.isFetching}
              onRetry={() => void audit.refetch()}
            />
          ) : audit.data.length ? (
            <>
              <ul aria-label="Activity" className="card">
                {audit.data.map((entry) => (
                  <Row key={entry.id} entry={entry} who={nameOf(entry.user_id)} />
                ))}
              </ul>
              <div role="alert">
                {audit.isFetchNextPageError && (
                  <div className="mt-3">
                    <Notice silent tone="error" title="Couldn't load more">
                      {describeError(audit.error).detail}
                    </Notice>
                  </div>
                )}
              </div>
              {audit.hasNextPage && (
                <div className="mt-4 flex justify-center">
                  <Button
                    type="button"
                    variant="secondary"
                    busy={audit.isFetchingNextPage}
                    onClick={() => void audit.fetchNextPage()}
                  >
                    Load more
                  </Button>
                </div>
              )}
            </>
          ) : (
            <EmptyState title="No activity yet">
              Creating, changing and deleting projects, sources and files shows up here.
            </EmptyState>
          )}
        </div>
      </main>
    </AppShell>
  )
}
