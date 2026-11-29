import { MessageSquare } from 'lucide-react'
import { useRef } from 'react'
import { Link, useParams } from 'react-router-dom'
import { ApiError, describeError } from '@/api/errors'
import { useDocuments, useProject, useSources } from '@/api/queries'
import { AddSource } from '@/features/sources/AddSource'
import { DocumentTable } from '@/features/sources/DocumentTable'
import { SourceTable } from '@/features/sources/SourceTable'
import { AppShell } from '@/ui/AppShell'
import { buttonShape } from '@/ui/Button'
import { cn } from '@/ui/cn'
import { Notice } from '@/ui/Notice'
import { PageHeader } from '@/ui/PageHeader'
import { useTitle } from '@/ui/useTitle'

function ProjectSources({ projectId }: { projectId: string }) {
  const project = useProject(projectId)
  // Both are read here, so each poll interval sees changes in either list.
  const sources = useSources(projectId)
  const documents = useDocuments(projectId)
  const headingRef = useRef<HTMLHeadingElement>(null)
  const formRef = useRef<HTMLFormElement>(null)

  const missing = project.error instanceof ApiError && project.error.status === 404
  useTitle(project.data ? `Sources · ${project.data.name}` : 'Sources')

  const toForm = () =>
    formRef.current
      ?.querySelector<HTMLElement>('input:not([type="radio"]), textarea, select')
      ?.focus()

  return (
    <AppShell
      current="sources"
      project={missing ? undefined : { id: projectId, name: project.data?.name }}
    >
      <main className="px-4 py-5 sm:px-9 sm:py-6">
        <PageHeader
          headingRef={headingRef}
          title="Sources"
          subtitle="What this project can answer from."
          action={
            !missing && (
              <Link
                to={`/app/p/${projectId}`}
                className={cn(buttonShape, 'bg-blue text-white hover:brightness-90')}
              >
                <MessageSquare aria-hidden="true" className="size-4" />
                Ask a question
              </Link>
            )
          }
        />

        <div className="mt-6 flex max-w-[65.5rem] flex-col gap-5">
          {missing ? (
            <Notice
              tone="error"
              title={describeError(project.error).title}
              action={
                <Link to="/app" className="font-bold text-blue underline">
                  Back to projects
                </Link>
              }
            >
              {describeError(project.error).detail}
            </Notice>
          ) : (
            <>
              <AddSource projectId={projectId} formRef={formRef} />
              <SourceTable
                projectId={projectId}
                query={sources}
                onAdd={toForm}
                headingRef={headingRef}
              />
              <DocumentTable projectId={projectId} query={documents} />
            </>
          )}
        </div>
      </main>
    </AppShell>
  )
}

export default function Sources() {
  const { projectId = '' } = useParams()
  // Keyed, so nothing typed or reported carries over to another project.
  return <ProjectSources key={projectId} projectId={projectId} />
}
