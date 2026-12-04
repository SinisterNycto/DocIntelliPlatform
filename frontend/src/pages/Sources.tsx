import { MessageSquare } from 'lucide-react'
import { useEffect, useRef, useState } from 'react'
import { Link, useLocation, useNavigate, useParams } from 'react-router-dom'
import { ApiError } from '@/api/errors'
import { useDocuments, useProject, useSources } from '@/api/queries'
import type { SampleState } from '@/features/sample/sample'
import { AddSource } from '@/features/sources/AddSource'
import { DocumentTable } from '@/features/sources/DocumentTable'
import { SourceTable } from '@/features/sources/SourceTable'
import { Announcement, type Message } from '@/ui/Announcement'
import { AppShell } from '@/ui/AppShell'
import { buttonShape } from '@/ui/Button'
import { cn } from '@/ui/cn'
import { MissingProject } from '@/ui/MissingProject'
import { PageHeader } from '@/ui/PageHeader'
import { useTitle } from '@/ui/useTitle'

function ProjectSources({ projectId }: { projectId: string }) {
  const project = useProject(projectId)
  // Both are read here, so each poll interval sees changes in either list.
  const sources = useSources(projectId)
  const documents = useDocuments(projectId)
  const headingRef = useRef<HTMLHeadingElement>(null)
  const formRef = useRef<HTMLFormElement>(null)

  // Only what the API says: nothing is shown to a member before it is known.
  const canManage = project.data?.can_manage === true
  // A member only once the project has answered: the copy for one must not flash for an admin.
  const isMember = project.data !== undefined && !project.data.can_manage
  const missing = project.error instanceof ApiError && project.error.status === 404
  useTitle(project.data ? `Sources · ${project.data.name}` : 'Sources')

  // What the page that sent the reader here could not do (the sample docs' source).
  const location = useLocation()
  const navigate = useNavigate()
  const [notice, setNotice] = useState<Message | null>(null)
  useEffect(() => {
    const given = (location.state as SampleState | null)?.notice
    if (!given) return
    // Set after the first render, so the live region announces it.
    setNotice(given)
    // Once: reloading the page or coming back to it does not bring it back.
    void navigate(location.pathname, { replace: true, state: null })
  }, [location.state, location.pathname, navigate])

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
        {/* As wide as the cards under it. */}
        <div className="max-w-[65.5rem]">
          <Announcement message={notice} />
        </div>

        <div className="mt-6 flex max-w-[65.5rem] flex-col gap-5">
          {missing ? (
            <MissingProject error={project.error} />
          ) : (
            <>
              {canManage && <AddSource projectId={projectId} formRef={formRef} />}
              <SourceTable
                projectId={projectId}
                canManage={canManage}
                isMember={isMember}
                query={sources}
                onAdd={toForm}
                headingRef={headingRef}
              />
              <DocumentTable projectId={projectId} query={documents} canManage={canManage} />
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
