import { useRef } from 'react'
import { Link, useParams } from 'react-router-dom'
import { ApiError, describeError } from '@/api/errors'
import { useDocuments, useProject, useSources } from '@/api/queries'
import { AddSource } from '@/features/sources/AddSource'
import { DocumentTable } from '@/features/sources/DocumentTable'
import { SourceTable } from '@/features/sources/SourceTable'
import { AppPage } from '@/ui/AppPage'
import { Button } from '@/ui/Button'
import { Notice } from '@/ui/Notice'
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

  const crumbs = (
    <nav aria-label="Breadcrumb" className="flex min-w-0 items-center gap-2">
      <span aria-hidden="true" className="text-muted">
        /
      </span>
      {project.data && (
        <Link
          to={`/app/p/${projectId}`}
          className="truncate text-blue underline pointer-coarse:py-3"
        >
          {project.data.name}
        </Link>
      )}
    </nav>
  )

  return (
    <AppPage
      crumbs={crumbs}
      aside={!missing && <AddSource projectId={projectId} formRef={formRef} />}
    >
      <div className="flex flex-wrap items-center justify-between gap-2">
        <h1 ref={headingRef} tabIndex={-1} className="text-xl font-semibold">
          Sources
        </h1>
        {/* On narrow screens the form is below the lists. */}
        {!missing && (
          <Button type="button" variant="secondary" onClick={toForm} className="lg:hidden">
            Add a source
          </Button>
        )}
      </div>

      {missing ? (
        <div className="mt-4">
          <Notice
            tone="error"
            title={describeError(project.error).title}
            action={
              <Link to="/app" className="text-blue underline">
                Back to projects
              </Link>
            }
          >
            {describeError(project.error).detail}
          </Notice>
        </div>
      ) : (
        <>
          <SourceTable
            projectId={projectId}
            query={sources}
            onAdd={toForm}
            headingRef={headingRef}
          />
          <DocumentTable projectId={projectId} query={documents} />
        </>
      )}
    </AppPage>
  )
}

export default function Sources() {
  const { projectId = '' } = useParams()
  // Keyed, so nothing typed or reported carries over to another project.
  return <ProjectSources key={projectId} projectId={projectId} />
}
