import { useMutation, useQueryClient } from '@tanstack/react-query'
import { useId, useRef, useState, type FormEvent, type RefObject } from 'react'
import { Link, useNavigate } from 'react-router-dom'
import { useApi, type Schema } from '@/api/client'
import { describeError, unwrap } from '@/api/errors'
import { useProjects } from '@/api/queries'
import { Announcement, errorMessage, type Message } from '@/ui/Announcement'
import { AppPage } from '@/ui/AppPage'
import { Button } from '@/ui/Button'
import { ConfirmDialog } from '@/ui/ConfirmDialog'
import { EmptyState } from '@/ui/EmptyState'
import { Field } from '@/ui/Field'
import { Notice } from '@/ui/Notice'
import { formatDate } from '@/ui/formatDate'
import { Skeleton } from '@/ui/Skeleton'
import { useConfirmDelete } from '@/ui/useConfirmDelete'

type Project = Schema['ProjectOut']

function NewProject({ nameRef }: { nameRef: RefObject<HTMLInputElement | null> }) {
  const api = useApi()
  const client = useQueryClient()
  const navigate = useNavigate()
  const titleId = useId()
  const [name, setName] = useState('')
  const [description, setDescription] = useState('')
  const [nameError, setNameError] = useState('')
  const create = useMutation({
    mutationFn: (body: Schema['ProjectCreate']) => unwrap(api.POST('/api/projects', { body })),
    onSuccess: () => client.invalidateQueries({ queryKey: ['projects'], exact: true }),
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
      // Not called if the user has left the page meanwhile, so nobody is moved around.
      { onSuccess: (project) => navigate(`/app/p/${project.id}/sources`) },
    )
  }

  return (
    <form aria-labelledby={titleId} noValidate onSubmit={submit} className="flex flex-col gap-4">
      <h2 id={titleId} className="text-lg font-semibold">
        New project
      </h2>
      <Field label="Name" error={nameError}>
        <input
          ref={nameRef}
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
        <Button type="submit" busy={create.isPending}>
          Create project
        </Button>
        <Announcement message={create.error ? errorMessage(create.error) : null} />
      </div>
    </form>
  )
}

function ProjectRow({ project, onDelete }: { project: Project; onDelete: () => void }) {
  return (
    <li className="flex flex-wrap items-center gap-x-4 gap-y-1 border-b py-3">
      <div className="min-w-0 flex-1 basis-56 wrap-anywhere">
        <Link to={`/app/p/${project.id}`} className="font-semibold text-blue underline">
          {project.name}
        </Link>
        {project.description && <p>{project.description}</p>}
        <p className="text-xs text-muted">Created {formatDate(project.created_at)}</p>
      </div>
      <div className="-mx-3 flex items-center gap-1">
        <Link
          to={`/app/p/${project.id}/sources`}
          aria-label={`Sources of ${project.name}`}
          className="inline-flex min-h-10 items-center rounded-md px-3 font-semibold text-blue no-underline hover:bg-ink/5 pointer-coarse:min-h-11"
        >
          Sources
        </Link>
        <Button
          type="button"
          variant="quiet"
          aria-label={`Delete ${project.name}`}
          onClick={onDelete}
          className="px-3 text-danger"
        >
          Delete
        </Button>
      </div>
    </li>
  )
}

export default function Projects() {
  const api = useApi()
  const client = useQueryClient()
  const projects = useProjects()
  const nameRef = useRef<HTMLInputElement>(null)
  const headingRef = useRef<HTMLHeadingElement>(null)
  const [message, setMessage] = useState<Message | null>(null)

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

  const failure = projects.isError && !projects.data ? describeError(projects.error) : null

  return (
    <AppPage aside={<NewProject nameRef={nameRef} />}>
      <h1 ref={headingRef} tabIndex={-1} className="text-xl font-semibold">
        Projects
      </h1>
      <Announcement message={message} />

      <div className="mt-4">
        {projects.isPending ? (
          <div role="status" className="space-y-3 border-t-2 border-ink pt-4">
            <span className="sr-only">Loading projects</span>
            <Skeleton className="w-1/3" />
            <Skeleton className="w-2/3" />
            <Skeleton className="mt-6 w-1/4" />
            <Skeleton className="w-1/2" />
          </div>
        ) : failure ? (
          <Notice
            tone="error"
            title={failure.title}
            action={
              <Button
                type="button"
                variant="secondary"
                busy={projects.isFetching}
                onClick={() => void projects.refetch()}
              >
                Try again
              </Button>
            }
          >
            {failure.detail}
          </Notice>
        ) : projects.data?.length ? (
          <ul aria-label="Your projects" className="border-t-2 border-ink">
            {projects.data.map((project) => (
              <ProjectRow
                key={project.id}
                project={project}
                onDelete={() => removal.ask(project)}
              />
            ))}
          </ul>
        ) : (
          <EmptyState
            title="No projects yet"
            action={
              <Button type="button" variant="secondary" onClick={() => nameRef.current?.focus()}>
                Create a project
              </Button>
            }
          >
            A project holds one set of documentation. Add its sources, then ask questions about
            them.
          </EmptyState>
        )}
      </div>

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
    </AppPage>
  )
}
