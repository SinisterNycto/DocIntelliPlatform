import { useMutation, useQueryClient } from '@tanstack/react-query'
import { FileText, GitBranch, Globe } from 'lucide-react'
import { useId, useState, type FormEvent, type RefObject } from 'react'
import { useApi, type Schema } from '@/api/client'
import { unwrap } from '@/api/errors'
import { useWorkspace } from '@/api/queries'
import { Announcement, errorMessage, type Message } from '@/ui/Announcement'
import { Button } from '@/ui/Button'
import { Field } from '@/ui/Field'
import { Notice } from '@/ui/Notice'
import { SCHEDULE_OPTIONS, type Schedule } from './schedule'
import { UPLOAD_ACCEPT, uploadProblem } from './upload'

type SourceType = Schema['SourceOut']['type']
type Kind = SourceType | 'upload'

const KINDS = [
  ['url', 'Web page', Globe],
  ['sitemap', 'Whole site', Globe],
  ['git', 'Git repository', GitBranch],
  ['upload', 'Upload a file', FileText],
] as const

const HOSTED_NOTICE =
  "On this hosted demo, your documents are stored on the demo server and passages are sent to Google's Gemini to write answers. Run DocIntelli yourself to keep them private."

const DEFAULT_SCHEDULE: Record<SourceType, Schedule> = {
  url: 'off',
  sitemap: 'weekly',
  git: 'weekly',
}

const ADDRESS: Record<SourceType, { label: string; hint: string; placeholder: string }> = {
  url: {
    label: 'Address',
    hint: 'A web page, PDF, Markdown or text file.',
    placeholder: 'Paste a web address',
  },
  sitemap: {
    label: 'Address',
    hint: 'A site or its sitemap.xml. Only pages on that host are added.',
    placeholder: 'Paste the address of the site',
  },
  git: {
    label: 'Repository address',
    hint: 'A public GitHub or GitLab repository, starting with https://',
    placeholder: 'Paste the address of the repository',
  },
}

const EMPTY = { url: '', maxPages: '', pathPrefix: '', ref: '', paths: '' }
type Values = typeof EMPTY
type Errors = Partial<Record<keyof Values | 'file', string>>

/** Fields are sent only when filled in: the server has the defaults. */
type SourceBody = { type: SourceType; url: string; schedule: Schedule } & Partial<{
  max_pages: number
  path_prefix: string
  ref: string
  paths: string[]
}>

const lines = (text: string) =>
  text
    .split('\n')
    .map((line) => line.trim())
    .filter(Boolean)

// The same rules as the API, so a mistake is named at its field.
function problems(kind: SourceType, values: Values): Errors {
  const found: Errors = {}
  const url = values.url.trim()
  if (!url) found.url = 'Enter an address.'
  else if (!/^https?:\/\/[^/\s]+\S*$/i.test(url)) {
    found.url = 'Enter a full address that starts with http:// or https://'
  }
  if (kind === 'sitemap') {
    const pages = Number(values.maxPages)
    if (values.maxPages && !(Number.isInteger(pages) && pages >= 1 && pages <= 1000)) {
      found.maxPages = 'Enter a whole number from 1 to 1000.'
    }
    const prefix = values.pathPrefix.trim()
    if (prefix && !/^\/[^\s?#]*$/.test(prefix)) {
      found.pathPrefix = 'Start the path with /, like /docs/, with no spaces, ? or #.'
    }
  }
  if (kind === 'git') {
    const ref = values.ref.trim()
    if (ref && !/^[A-Za-z0-9._/-]+$/.test(ref)) {
      found.ref = 'Use only letters, numbers and . _ - /'
    }
    const paths = lines(values.paths)
    if (paths.length > 20) found.paths = 'Enter at most 20 paths.'
    else if (paths.some((path) => path.split(/[/\\]/).includes('..'))) {
      found.paths = 'Paths must not contain ".."'
    }
  }
  return found
}

function sourceBody(kind: SourceType, values: Values, schedule: Schedule): SourceBody {
  const body: SourceBody = { type: kind, url: values.url.trim(), schedule }
  if (kind === 'sitemap') {
    if (values.maxPages) body.max_pages = Number(values.maxPages)
    if (values.pathPrefix.trim()) body.path_prefix = values.pathPrefix.trim()
  }
  if (kind === 'git') {
    if (values.ref.trim()) body.ref = values.ref.trim()
    if (lines(values.paths).length) body.paths = lines(values.paths)
  }
  return body
}

export type AddSourceProps = {
  projectId: string
  formRef: RefObject<HTMLFormElement | null>
}

export function AddSource({ projectId, formRef }: AddSourceProps) {
  const api = useApi()
  const client = useQueryClient()
  // Unknown while loading: nothing is said until the server answers.
  const hosted = useWorkspace().data?.hosted_mode === true
  const titleId = useId()
  const scheduleId = useId()
  const [kind, setKind] = useState<Kind>('url')
  const [values, setValues] = useState(EMPTY)
  const [schedules, setSchedules] = useState(DEFAULT_SCHEDULE)
  const [file, setFile] = useState<File | null>(null)
  // A file input can only be emptied by replacing it.
  const [fileKey, setFileKey] = useState(0)
  const [errors, setErrors] = useState<Errors>({})
  const params = { path: { project_id: projectId } }

  const add = useMutation({
    mutationFn: async (input: SourceBody | File): Promise<unknown> => {
      if (input instanceof File) {
        const form = new FormData()
        form.append('file', input)
        // openapi-fetch sends FormData as it is; the generated type only knows JSON.
        const body = form as unknown as Schema['Body_upload_file']
        return unwrap(api.POST('/api/projects/{project_id}/uploads', { params, body }))
      }
      // The generated type marks fields with a server default as required.
      const body = input as Schema['UrlSourceCreate']
      return unwrap(api.POST('/api/projects/{project_id}/sources', { params, body }))
    },
    onSuccess: (_result, input) => {
      if (input instanceof File) {
        setFile(null)
        setFileKey((key) => key + 1)
      } else {
        setValues(EMPTY)
      }
      void client.invalidateQueries({ queryKey: ['sources', projectId] })
      void client.invalidateQueries({ queryKey: ['documents', projectId] })
    },
  })

  const message: Message | null = add.error
    ? errorMessage(add.error)
    : add.isSuccess
      ? add.variables instanceof File
        ? {
            tone: 'info',
            title: 'File uploaded',
            detail: 'Its progress is shown under Documents.',
          }
        : { tone: 'info', title: 'Source added', detail: 'Its first sync has started.' }
      : null

  const set = (name: keyof Values, value: string) => {
    setValues((current) => ({ ...current, [name]: value }))
    setErrors((current) => ({ ...current, [name]: undefined }))
  }
  const text = (name: keyof Values) => ({
    name,
    value: values[name],
    onChange: (event: { target: { value: string } }) => set(name, event.target.value),
    autoComplete: 'off',
    spellCheck: false,
  })

  const submit = (event: FormEvent<HTMLFormElement>) => {
    event.preventDefault()
    if (add.isPending) return
    add.reset()
    const found: Errors =
      kind === 'upload'
        ? file
          ? { file: uploadProblem(file) }
          : { file: 'Choose a file to upload.' }
        : problems(kind, values)
    setErrors(found)
    const first = Object.entries(found).find(([, problem]) => problem)?.[0]
    if (first) {
      const control = event.currentTarget.elements.namedItem(first)
      if (control instanceof HTMLElement) control.focus()
      return
    }
    if (kind === 'upload') add.mutate(file!)
    else add.mutate(sourceBody(kind, values, schedules[kind]))
  }

  // Beside the field it sends.
  const submitButton = (
    <Button
      type="submit"
      aria-label={kind === 'upload' ? 'Upload file' : 'Add source'}
      busy={add.isPending}
      className="shrink-0 px-4.5"
    >
      {kind === 'upload' ? 'Upload' : 'Add'}
    </Button>
  )

  return (
    <form
      ref={formRef}
      aria-labelledby={titleId}
      noValidate
      onSubmit={submit}
      className="card flex flex-col gap-3 p-4 sm:p-4.5"
    >
      <h2 id={titleId} className="text-base font-extrabold">
        Add a source
      </h2>

      {/* Static, so not a live region: it is read with the form, not announced on arrival. */}
      {hosted && (
        <Notice
          tone="info"
          silent
          // Two sentences to read, not a heading: set as body text, not bold.
          title={<span className="font-normal">{HOSTED_NOTICE}</span>}
        />
      )}

      <fieldset disabled={add.isPending}>
        <legend className="sr-only">Type</legend>
        <div className="flex flex-wrap gap-2">
          {KINDS.map(([value, label, Icon]) => (
            <label
              key={value}
              className="flex min-h-9 cursor-pointer items-center gap-1.5 rounded-full px-3.5 font-bold shadow-[inset_0_0_0_1px_var(--color-line)] transition-colors duration-150 hover:bg-page has-checked:bg-wash has-checked:text-navy has-checked:shadow-[inset_0_0_0_1.5px_var(--color-blue)] has-focus-visible:outline-2 has-focus-visible:outline-offset-2 has-focus-visible:outline-blue pointer-coarse:min-h-11"
            >
              <input
                type="radio"
                name="kind"
                value={value}
                checked={kind === value}
                onChange={() => {
                  setKind(value)
                  setErrors({})
                  add.reset()
                }}
                className="sr-only"
              />
              <Icon aria-hidden="true" className="size-4 shrink-0" />
              {label}
            </label>
          ))}
        </div>
      </fieldset>

      {kind === 'upload' ? (
        <Field
          label="File"
          hint="PDF up to 25 MB; Markdown, reStructuredText or plain text up to 5 MB."
          error={errors.file}
          action={submitButton}
          bare
        >
          <input
            key={fileKey}
            type="file"
            name="file"
            accept={UPLOAD_ACCEPT}
            disabled={add.isPending}
            onChange={(event) => {
              setFile(event.target.files?.[0] ?? null)
              setErrors({})
              add.reset()
            }}
            className="file:mr-3 file:rounded-md file:border-0 file:bg-wash file:px-3 file:py-0.5 file:font-bold file:text-navy"
          />
        </Field>
      ) : (
        <>
          <Field
            label={ADDRESS[kind].label}
            hint={ADDRESS[kind].hint}
            error={errors.url}
            action={submitButton}
            bare
          >
            <input
              type="url"
              required
              maxLength={2048}
              placeholder={ADDRESS[kind].placeholder}
              {...text('url')}
            />
          </Field>

          {kind !== 'url' && (
            <div className="grid items-start gap-3 sm:grid-cols-2">
              {kind === 'sitemap' && (
                <>
                  <Field
                    label="Path prefix (optional)"
                    hint="Only pages whose path starts with this, like /docs/"
                    error={errors.pathPrefix}
                  >
                    <input maxLength={200} {...text('pathPrefix')} />
                  </Field>
                  <Field
                    label="Most pages (optional)"
                    hint="A source holds at most 200 documents."
                    error={errors.maxPages}
                  >
                    <input type="number" min={1} max={1000} {...text('maxPages')} />
                  </Field>
                </>
              )}

              {kind === 'git' && (
                <>
                  <Field
                    label="Branch, tag or commit (optional)"
                    hint="Left empty: the default branch."
                    error={errors.ref}
                  >
                    <input maxLength={200} {...text('ref')} />
                  </Field>
                  <Field
                    label="Folders or files (optional)"
                    hint="One per line, like docs. Left empty: the whole repository."
                    error={errors.paths}
                  >
                    <textarea rows={3} {...text('paths')} />
                  </Field>
                </>
              )}
            </div>
          )}

          <div className="flex items-center gap-2">
            <label htmlFor={scheduleId} className="font-bold">
              Schedule
            </label>
            <select
              id={scheduleId}
              value={schedules[kind]}
              onChange={(event) =>
                setSchedules({ ...schedules, [kind]: event.target.value as Schedule })
              }
              className="control w-auto py-1"
            >
              {SCHEDULE_OPTIONS}
            </select>
            <span className="text-[0.78rem] text-muted">How often it is read again.</span>
          </div>
        </>
      )}

      {/* Mounted before anything happens, so what appears in it is announced. */}
      <div className="-mt-3">
        <Announcement message={message} />
      </div>
    </form>
  )
}
