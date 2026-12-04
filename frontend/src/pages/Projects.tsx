import { useMutation, useQueryClient } from '@tanstack/react-query'
import { ArrowRight, Plus, Trash2 } from 'lucide-react'
import { useEffect, useRef, useState, type FormEvent } from 'react'
import { Link, useNavigate } from 'react-router-dom'
import { useApi, type Schema } from '@/api/client'
import { unwrap } from '@/api/errors'
import { useProjects, useWorkspace } from '@/api/queries'
import { WorkspaceSwitcher } from '@/auth/provider'
import { SampleDocsButton } from '@/features/sample/SampleDocsButton'
import { Announcement, errorMessage, type Message } from '@/ui/Announcement'
import { AppShell } from '@/ui/AppShell'
import { Button } from '@/ui/Button'
import { ConfirmDialog } from '@/ui/ConfirmDialog'
import { Dialog } from '@/ui/Dialog'
import { EmptyState } from '@/ui/EmptyState'
import { Field } from '@/ui/Field'
import { formatDate } from '@/ui/formatDate'
import { LoadFailure, LoadingRows } from '@/ui/ListState'
import { PageHeader } from '@/ui/PageHeader'
import { useConfirmDelete } from '@/ui/useConfirmDelete'
import { useLayout } from '@/ui/useLayout'
import { useTitle } from '@/ui/useTitle'

type Project = Schema['ProjectOut']

function NewProject({
  onCancel,
  onLateError,
}: {
  onCancel: () => void
  /** It failed after the form was closed, so the page has to say so. */
  onLateError: (name: string, error: unknown) => void
}) {
  const api = useApi()
  const client = useQueryClient()
  const navigate = useNavigate()
  const nameRef = useRef<HTMLInputElement>(null)
  const [name, setName] = useState('')
  const [description, setDescription] = useState('')
  const [nameError, setNameError] = useState('')
  const closed = useRef(false)
  useEffect(() => {
    closed.current = false
    return () => void (closed.current = true)
  }, [])
  const create = useMutation({
    mutationFn: (body: Schema['ProjectCreate']) => unwrap(api.POST('/api/projects', { body })),
    onSuccess: () => client.invalidateQueries({ queryKey: ['projects'], exact: true }),
    // These run even once the dialog has gone; the ones given to `mutate` do not.
    onError: (error, body) => {
      if (closed.current) onLateError(body.name, error)
    },
  })

  const submit = (event: FormEvent) => {
    event.preventDefault()
    if (create.isPending) return
    if (!name.trim()) {
      setNameError('Give the project a name.')
      nameRef.current?.focus()
      return
    }
    create.mutate(
      { name: name.trim(), description: description.trim() },
      // Not called if the user has closed the form or left the page, so nobody is moved around.
      { onSuccess: (project) => navigate(`/app/p/${project.id}/sources`) },
    )
  }

  return (
    <form aria-label="New project" noValidate onSubmit={submit} className="flex flex-col gap-4">
      <Field label="Name" error={nameError}>
        <input
          ref={nameRef}
          name="name"
          required
          maxLength={100}
          autoComplete="off"
          value={name}
          onChange={(event) => {
            setName(event.target.value)
            setNameError('')
          }}
        />
      </Field>
      <Field label="Description (optional)">
        <textarea
          rows={3}
          maxLength={500}
          value={description}
          onChange={(event) => setDescription(event.target.value)}
        />
      </Field>
      <div>
        <div className="flex flex-wrap justify-end gap-2">
          <Button type="button" variant="secondary" onClick={onCancel}>
            Cancel
          </Button>
          <Button type="submit" busy={create.isPending}>
            Create project
          </Button>
        </div>
        <Announcement message={create.error ? errorMessage(create.error) : null} />
      </div>
    </form>
  )
}

/** The pages of a project, stacked, with its initial on the front one. */
function Stack({ name }: { name: string }) {
  const page = 'absolute top-0 h-13 w-10.5 rounded-[7px]'
  return (
    <div aria-hidden="true" className="relative h-14 w-13 shrink-0">
      <span className={`${page} left-2 rotate-10 bg-stack`} />
      <span className={`${page} left-1 rotate-3 bg-highlight`} />
      <span
        className={`${page} left-0 grid -rotate-5 place-items-center bg-blue text-xl font-extrabold text-white`}
      >
        {/* The first character, whole even outside the basic plane. */}
        {Array.from(name.trim())[0]}
      </span>
    </div>
  )
}

// Above the card's stretched link, so they can be pressed themselves.
const aside =
  'relative z-10 inline-flex min-h-8 items-center justify-center rounded-lg text-[0.78rem] font-bold text-muted hover:bg-page pointer-coarse:min-h-11'

function ProjectCard({ project, onDelete }: { project: Project; onDelete: () => void }) {
  return (
    <li className="card group relative flex min-h-54 flex-col gap-2 p-5 transition-[translate] duration-150 hover:-translate-y-0.5">
      <div className="mb-2 flex items-start justify-between gap-3">
        <Stack name={project.name} />
        <div className="-mt-1 -mr-1.5 flex items-center">
          <Link
            to={`/app/p/${project.id}/sources`}
            aria-label={`Sources of ${project.name}`}
            className={`${aside} px-2.5 hover:text-blue`}
          >
            Sources
          </Link>
          {project.can_manage && (
            <button
              type="button"
              aria-label={`Delete ${project.name}`}
              onClick={onDelete}
              className={`${aside} w-8 hover:text-danger pointer-coarse:w-11`}
            >
              <Trash2 aria-hidden="true" className="size-4" />
            </button>
          )}
        </div>
      </div>
      <h2 className="text-base font-extrabold wrap-anywhere">
        {/* Stretched over the card: pressing anywhere on it opens the chat. */}
        <Link
          to={`/app/p/${project.id}`}
          className="after:absolute after:inset-0 after:rounded-2xl focus-visible:outline-none focus-visible:after:outline-2 focus-visible:after:outline-offset-2 focus-visible:after:outline-blue"
        >
          {project.name}
        </Link>
      </h2>
      {project.description && (
        <p className="line-clamp-3 text-muted wrap-anywhere">{project.description}</p>
      )}
      <div className="mt-auto flex items-center justify-between gap-3 border-t border-faint pt-3">
        <span className="text-[0.78rem] text-muted">Created {formatDate(project.created_at)}</span>
        <span
          aria-hidden="true"
          className="inline-flex items-center gap-1 font-extrabold text-blue group-hover:underline"
        >
          Open
          <ArrowRight className="size-4" />
        </span>
      </div>
    </li>
  )
}

// By the width of the column, which the rail takes from: three at most.
const grid = 'grid grid-cols-1 gap-5 @[27rem]:grid-cols-2 @[52rem]:grid-cols-3'

export default function Projects() {
  useTitle('Projects')
  const api = useApi()
  const client = useQueryClient()
  const projects = useProjects()
  const workspace = useWorkspace()
  // Only what the API says: until it has answered, nobody is offered anything.
  const canCreate = workspace.data?.can_manage === true
  const phone = useLayout() === 'phone'
  const headingRef = useRef<HTMLHeadingElement>(null)
  const [message, setMessage] = useState<Message | null>(null)
  const [creating, setCreating] = useState(false)

  const startNew = () => {
    setMessage(null)
    setCreating(true)
  }

  const removal = useConfirmDelete<Project>({
    remove: async (project) => {
      setMessage(null)
      await unwrap(
        api.DELETE('/api/projects/{project_id}', { params: { path: { project_id: project.id } } }),
      )
    },
    onDeleted: (project) => {
      client.setQueryData<Project[]>(['projects'], (list) =>
        list?.filter((item) => item.id !== project.id),
      )
      client.removeQueries({ queryKey: ['projects', project.id] })
      void client.invalidateQueries({ queryKey: ['projects'], exact: true })
      setMessage({ tone: 'info', title: `Deleted ${project.name}` })
    },
    onLateError: (project, error) =>
      setMessage(errorMessage(error, `Couldn't delete ${project.name}`)),
    returnFocus: headingRef,
  })

  return (
    <AppShell current="projects">
      <main className="px-4 py-5 sm:px-9 sm:py-6">
        <PageHeader
          headingRef={headingRef}
          title="Projects"
          subtitle="Each project is one set of documentation you can ask about."
          action={
            // Clerk's menu does not work in the phone's drawer, so it is here instead.
            (phone || canCreate) && (
              <div className="flex flex-wrap items-center gap-3">
                {phone && <WorkspaceSwitcher placement="page" />}
                {canCreate && (
                  <Button type="button" onClick={startNew}>
                    <Plus aria-hidden="true" className="size-4" />
                    New project
                  </Button>
                )}
              </div>
            )
          }
        />
        {/* As wide as the cards under it. */}
        <div className="max-w-[65.5rem]">
          <Announcement message={message} />
        </div>

        <div className="@container mt-6 max-w-[65.5rem]">
          {projects.isPending ? (
            <LoadingRows label="Loading projects" />
          ) : !projects.data ? (
            <LoadFailure
              error={projects.error}
              retrying={projects.isFetching}
              onRetry={() => void projects.refetch()}
            />
          ) : projects.data.length ? (
            <ul aria-label="Your projects" className={grid}>
              {projects.data.map((project) => (
                <ProjectCard
                  key={project.id}
                  project={project}
                  onDelete={() => removal.ask(project)}
                />
              ))}
              {canCreate && (
                <li className="flex">
                  <button
                    type="button"
                    onClick={startNew}
                    className="flex min-h-54 w-full flex-col items-center justify-center gap-2 rounded-2xl border-2 border-dashed border-stack font-extrabold text-blue transition-colors duration-150 hover:border-blue hover:bg-chip"
                  >
                    <Plus aria-hidden="true" className="size-8" />
                    New project
                  </button>
                </li>
              )}
            </ul>
          ) : (
            <EmptyState
              title="No projects yet"
              action={
                canCreate && (
                  // One action leads: the sample shows the product in a minute. Starting
                  // from nothing stays beside it, quieter, as "New project" does above.
                  <div className="flex flex-wrap items-center justify-center gap-x-2 gap-y-1">
                    <SampleDocsButton onStart={() => setMessage(null)} onError={setMessage} />
                    <Button type="button" variant="quiet" onClick={startNew}>
                      Create a project
                    </Button>
                  </div>
                )
              }
            >
              {workspace.data && !canCreate
                ? 'An admin has to create one. A project holds one set of documentation you can then ask about.'
                : 'A project holds one set of documentation. Add its sources, then ask questions about them.'}
            </EmptyState>
          )}
        </div>
      </main>

      <Dialog
        open={creating}
        title="New project"
        initialFocus="input[name=name]"
        onClose={() => setCreating(false)}
      >
        <NewProject
          onCancel={() => setCreating(false)}
          onLateError={(name, error) => setMessage(errorMessage(error, `Couldn't create ${name}`))}
        />
      </Dialog>

      <ConfirmDialog
        open={removal.target !== null}
        title={`Delete ${removal.target?.name ?? ''}?`}
        confirmLabel="Delete project"
        busy={removal.busy}
        error={removal.error}
        onConfirm={() => void removal.confirm()}
        onClose={removal.close}
      >
        <p>This removes the project and its sources, documents and chats. It cannot be undone.</p>
      </ConfirmDialog>
    </AppShell>
  )
}
