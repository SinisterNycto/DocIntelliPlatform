import { screen, waitFor, within } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { describe, expect, it, vi } from 'vitest'
import type { Schema } from '@/api/client'
import { document, source } from '@/features/sources/fixtures'
import { fakeApi, json, type Routes } from '@/test/fakeApi'
import { renderRoute } from '@/test/render'

vi.mock('@/auth/provider', () => import('@/auth/provider.stub'))

type State = { sources?: Schema['SourceOut'][]; documents?: Schema['DocumentOut'][] }

const project: Schema['ProjectOut'] = {
  id: 'p1',
  name: 'HTTP project',
  description: '',
  status: 'active',
  created_at: '2026-11-20T10:00:00Z',
  org_id: null,
  can_manage: true,
}

function setup(state: State = {}, routes: Routes = {}) {
  const data = { sources: state.sources ?? [], documents: state.documents ?? [] }
  const api = fakeApi({
    'GET /api/projects': () => json([project, { ...project, id: 'p2', name: 'Handbook' }]),
    'GET /api/projects/p1': () => json(project),
    'GET /api/projects/p1/sources': () => json(data.sources),
    'GET /api/projects/p1/documents': () => json(data.documents),
    'POST /api/projects/p1/sources': () => json(source(), 202),
    'POST /api/projects/p1/uploads': () => json({ document_id: 'd9', version: 1 }, 202),
    ...routes,
  })
  const view = renderRoute('/app/p/p1/sources')
  // Not applying `accept` lets a test choose a file the picker would have hidden.
  return { ...view, api, data, user: userEvent.setup({ applyAccept: false }) }
}

const addForm = () => screen.findByRole('form', { name: 'Add a source' })
const accepted = { status: 'accepted', message: 'started' }

async function openForm(type: string, state?: State, routes?: Routes) {
  const view = setup(state, routes)
  const form = await addForm()
  await view.user.click(within(form).getByRole('radio', { name: type }))
  const field = (name: string | RegExp) => within(form).getByRole('textbox', { name })
  const schedule = () => within(form).getByRole('combobox', { name: 'Schedule' })
  const submit = () => view.user.click(within(form).getByRole('button', { name: 'Add source' }))
  const sent = () => view.api.made('POST /api/projects/p1/sources').map((call) => call.body)
  return { ...view, form, field, schedule, submit, sent }
}

describe('Sources page', () => {
  it('names the project in the rail and links to its chat', async () => {
    setup()
    expect(await screen.findByRole('option', { name: 'HTTP project' })).toBeInTheDocument()
    expect(screen.getByRole('combobox', { name: 'Project' })).toHaveValue('p1')
    const rail = screen.getByRole('navigation', { name: 'Workspace' })
    expect(within(rail).getByRole('link', { name: 'Chat' })).toHaveAttribute('href', '/app/p/p1')
    expect(within(rail).getByRole('link', { name: 'Sources' })).toHaveAttribute(
      'aria-current',
      'page',
    )
    expect(screen.getByRole('link', { name: 'Ask a question' })).toHaveAttribute(
      'href',
      '/app/p/p1',
    )
    expect(screen.getByRole('heading', { level: 1, name: 'Sources' })).toBeInTheDocument()
  })

  it('stays on Sources when another project is chosen', async () => {
    const { router, user } = setup()
    await screen.findByRole('option', { name: 'Handbook' })
    await user.selectOptions(screen.getByRole('combobox', { name: 'Project' }), 'p2')
    await waitFor(() => expect(router.state.location.pathname).toBe('/app/p/p2/sources'))
  })

  it('shows skeletons while loading', async () => {
    const never = () => new Promise<Response>(() => {})
    setup({}, { 'GET /api/projects/p1/sources': never, 'GET /api/projects/p1/documents': never })
    expect(await screen.findByText('Loading sources')).toBeInTheDocument()
    expect(screen.getByText('Loading documents')).toBeInTheDocument()
  })

  it('says what to do when there is nothing yet', async () => {
    const { user } = setup()
    expect(await screen.findByRole('heading', { name: 'No sources yet' })).toBeInTheDocument()
    expect(screen.getByRole('heading', { name: 'No documents yet' })).toBeInTheDocument()
    await user.click(screen.getByRole('button', { name: 'Add the first source' }))
    expect(screen.getByRole('textbox', { name: 'Address' })).toHaveFocus()
  })

  it('says so when the project does not exist', async () => {
    const missing = () => json({ detail: 'project not found' }, 404)
    setup(
      {},
      {
        'GET /api/projects/p1': missing,
        'GET /api/projects/p1/sources': missing,
        'GET /api/projects/p1/documents': missing,
      },
    )
    expect(await screen.findByText('project not found')).toBeInTheDocument()
    expect(screen.getByRole('link', { name: 'Back to projects' })).toHaveAttribute('href', '/app')
    expect(screen.queryByRole('form', { name: 'Add a source' })).not.toBeInTheDocument()
  })
})

describe('Sources page for a member', () => {
  const member = { ...project, org_id: 'org_1', can_manage: false }

  function asMember(state: State = {}) {
    return setup(state, {
      'GET /api/projects/p1': () => json(member),
      'GET /api/projects': () => json([member]),
    })
  }

  it('lists what the project reads, without a way to add, upload, sync, schedule or delete', async () => {
    asMember({
      sources: [source()],
      documents: [document({ id: 'd1', filename: 'handbook.md' })],
    })
    expect(await screen.findByRole('list', { name: 'Sources' })).toBeInTheDocument()
    expect(await screen.findByText('handbook.md')).toBeInTheDocument()
    expect(screen.queryByRole('form', { name: 'Add a source' })).not.toBeInTheDocument()
    expect(screen.queryByRole('button', { name: /^More for / })).not.toBeInTheDocument()
    expect(screen.queryByRole('button', { name: /^Delete / })).not.toBeInTheDocument()
    expect(screen.queryByRole('button', { name: /^Sync now/ })).not.toBeInTheDocument()
    expect(screen.queryByRole('combobox', { name: /^Schedule/ })).not.toBeInTheDocument()
    expect(screen.queryByText('Upload a file')).not.toBeInTheDocument()
    expect(screen.getByRole('link', { name: 'Ask a question' })).toBeInTheDocument()
  })

  it('says an admin has to add sources when there are none', async () => {
    asMember()
    expect(await screen.findByText(/An admin has to add one/)).toBeInTheDocument()
    expect(screen.queryByRole('button', { name: 'Add the first source' })).not.toBeInTheDocument()
  })

  describe('before it is known whether the person is a member', () => {
    const noAdminCopy = () => {
      expect(screen.queryByText(/admin has to/i)).not.toBeInTheDocument()
      expect(screen.queryByRole('form', { name: 'Add a source' })).not.toBeInTheDocument()
      expect(screen.queryByRole('button', { name: 'Add the first source' })).not.toBeInTheDocument()
    }

    it('does not tell anyone to ask an admin while the project loads', async () => {
      setup({}, { 'GET /api/projects/p1': () => new Promise<Response>(() => {}) })
      expect(await screen.findByText('No sources yet')).toBeInTheDocument()
      expect(await screen.findByText('No documents yet')).toBeInTheDocument()
      noAdminCopy()
    })

    it('does not tell anyone to ask an admin when the project failed to load', async () => {
      setup({}, { 'GET /api/projects/p1': () => json({ detail: 'down' }, 500) })
      expect(await screen.findByText('No sources yet')).toBeInTheDocument()
      await waitFor(() => expect(screen.getByText('No documents yet')).toBeInTheDocument())
      // The project query tries once more, after a second, before it counts as failed.
      await new Promise((resolve) => setTimeout(resolve, 1500))
      noAdminCopy()
    })
  })

  it('hints at switching workspace when the project is not found', async () => {
    const missing = () => json({ detail: 'project not found' }, 404)
    setup(
      {},
      {
        'GET /api/projects/p1': missing,
        'GET /api/projects/p1/sources': missing,
        'GET /api/projects/p1/documents': missing,
      },
    )
    expect(await screen.findByText(/switch workspace/i)).toBeInTheDocument()
  })
})

describe('source list', () => {
  const sitemap = source({
    id: 's2',
    type: 'sitemap',
    config: { type: 'sitemap', url: 'https://docs.example.com', max_pages: 200, path_prefix: '/api/' },
    sync: {
      schedule: 'weekly',
      error: { code: 'removal_skipped', message: 'nothing was removed: x' },
      stats: { found: 14, queued: 0, unchanged: 0, removed: 0, skipped_quota: 3, failed: 0 },
    },
    documents: { total: 14, ready: 12, failed: 2 },
  })
  const row = (name: string) => screen.findByRole('listitem', { name })
  const more = (item: HTMLElement) => within(item).getByRole('button', { name: /^More for / })
  // A source's schedule and actions are behind its "more" button, unless it reported a problem.
  const options = async (user: ReturnType<typeof userEvent.setup>, name: string) => {
    const item = await row(name)
    if (more(item).getAttribute('aria-expanded') === 'false') await user.click(more(item))
    return item
  }

  it('keeps the schedule and actions behind a button, which Escape closes', async () => {
    const { user } = setup({ sources: [source()] })
    const item = await row('guide')
    expect(more(item)).toHaveAccessibleName('More for example.com/guide')
    expect(more(item)).toHaveAttribute('aria-expanded', 'false')
    expect(within(item).queryByRole('combobox')).not.toBeInTheDocument()
    expect(within(item).queryByRole('button', { name: /Sync now/ })).not.toBeInTheDocument()
    await user.click(more(item))
    expect(more(item)).toHaveAttribute('aria-expanded', 'true')
    within(item).getByRole('combobox').focus()
    await user.keyboard('{Escape}')
    expect(within(item).queryByRole('combobox')).not.toBeInTheDocument()
    expect(more(item)).toHaveFocus()
  })

  it('shows how far a source has been read', async () => {
    setup({
      sources: [
        source({ sync: { status: 'running' }, documents: { total: 23, ready: 14, working: 9 } }),
      ],
    })
    const item = await row('guide')
    expect(within(item).getByText('Reading')).toBeInTheDocument()
    const bar = within(item).getByRole('progressbar')
    expect(bar).toHaveAttribute('aria-valuenow', '14')
    expect(bar).toHaveAttribute('aria-valuemax', '23')
  })

  it('shows type, status, counts, schedule and errors in plain words', async () => {
    setup({ sources: [sitemap] })
    const item = await row('docs.example.com')
    expect(item).toHaveTextContent('Whole site')
    expect(item).toHaveTextContent('/api/')
    expect(within(item).getByText('Ready')).toBeInTheDocument()
    expect(item).toHaveTextContent('Last synced')
    // It reported a problem, so what to do about it is already open.
    expect(more(item)).toHaveAttribute('aria-expanded', 'true')
    expect(item).toHaveTextContent('12 of 14 documents ready')
    expect(item).toHaveTextContent('2 failed')
    expect(item).toHaveTextContent('3 skipped: the project is at its document limit')
    expect(item).toHaveTextContent('Nothing was removed')
    expect(within(item).getByRole('combobox')).toHaveValue('weekly')
  })

  it.each(['queued', 'running'] as const)('disables "Sync now" while %s', async (status) => {
    const { user } = setup({ sources: [source({ sync: { status } })] })
    const item = await options(user, 'guide')
    expect(within(item).getByRole('button', { name: /Sync now/ })).toBeDisabled()
  })

  it('starts a sync', async () => {
    const running = source({ sync: { status: 'queued' } })
    const { api, data, user } = setup({ sources: [source()] })
    api.routes['POST /api/sources/s1/sync'] = () => {
      data.sources = [running]
      return json(running, 202)
    }
    const item = await options(user, 'guide')
    await user.click(within(item).getByRole('button', { name: /Sync now/ }))
    await waitFor(() =>
      expect(within(item).getByRole('button', { name: /Sync now/ })).toBeDisabled(),
    )
    expect(item).toHaveTextContent('Queued')
    expect(api.made('POST /api/sources/s1/sync')).toHaveLength(1)
  })

  it('says why a sync could not start', async () => {
    const { user } = setup(
      { sources: [source()] },
      { 'POST /api/sources/s1/sync': () => json({ detail: 'a sync is already running' }, 409) },
    )
    const item = await options(user, 'guide')
    await user.click(within(item).getByRole('button', { name: /Sync now/ }))
    expect(await screen.findByText('a sync is already running')).toBeInTheDocument()
    expect(screen.getByText('a sync is already running').closest('[role="alert"]')).not.toBeNull()
  })

  it('shows a failed action in the row it belongs to', async () => {
    const other = source({ id: 's9', config: { type: 'url', url: 'https://other.example' } })
    const { user } = setup(
      { sources: [source(), other] },
      { 'POST /api/sources/s9/sync': () => json({ detail: 'a sync is already running' }, 409) },
    )
    const item = await options(user, 'other.example')
    await user.click(within(item).getByRole('button', { name: /Sync now/ }))
    expect(await within(item).findByText('a sync is already running')).toBeInTheDocument()
    expect(await row('guide')).not.toHaveTextContent('a sync is already running')
  })

  it('keeps focus on the schedule while it is being saved', async () => {
    const { user } = setup(
      { sources: [source()] },
      { 'PATCH /api/sources/s1': () => new Promise<Response>(() => {}) },
    )
    const select = within(await options(user, 'guide')).getByRole('combobox')
    await user.selectOptions(select, 'weekly')
    expect(select).toHaveValue('weekly')
    expect(select).toBeEnabled()
    expect(select).toHaveFocus()
  })

  it('changes the schedule', async () => {
    const daily = source({ sync: { schedule: 'daily' } })
    const { api, data, user } = setup({ sources: [source()] })
    api.routes['PATCH /api/sources/s1'] = () => {
      data.sources = [daily]
      return json(daily)
    }
    const item = await options(user, 'guide')
    await user.selectOptions(within(item).getByRole('combobox'), 'daily')
    await waitFor(() => expect(within(item).getByRole('combobox')).toHaveValue('daily'))
    expect(api.made('PATCH /api/sources/s1').map((c) => c.body)).toEqual([{ schedule: 'daily' }])
  })

  it('names a web page by the end of its address, and its actions by all of it', async () => {
    const { user } = setup({ sources: [source()] })
    const item = await options(user, 'guide')
    expect(within(item).getByText('guide')).toHaveAttribute('title', 'https://example.com/guide')
    expect(within(item).getByRole('button', { name: 'Delete example.com/guide' })).toBeEnabled()
  })

  it('confirms a delete, saying the documents go too', async () => {
    const { api, data, user } = setup({ sources: [sitemap] })
    api.routes['DELETE /api/sources/s2'] = () => {
      data.sources = []
      return json(accepted, 202)
    }
    const item = await options(user, 'docs.example.com')
    await user.click(within(item).getByRole('button', { name: 'Delete docs.example.com' }))
    const dialog = screen.getByRole('dialog', { name: 'Delete docs.example.com?' })
    expect(dialog).toHaveTextContent('every document it brought in (14 documents)')
    expect(api.made('DELETE /api/sources/s2')).toEqual([])

    await user.click(within(dialog).getByRole('button', { name: 'Delete source' }))
    expect(await screen.findByRole('heading', { name: 'No sources yet' })).toBeInTheDocument()
    expect(api.made('DELETE /api/sources/s2')).toHaveLength(1)
    expect(screen.getByRole('heading', { level: 1, name: 'Sources' })).toHaveFocus()
  })
})

describe('document list', () => {
  it('shows progress and why a document failed', async () => {
    setup({
      documents: [
        document({ status: 'embedding', progress: { done: 14, total: 22 } }),
        document({
          id: 'd2',
          filename: 'broken.pdf',
          status: 'failed',
          error: { code: 'internal', message: 'unexpected error while ingesting' },
        }),
      ],
    })
    expect(await screen.findByRole('row', { name: /handbook\.md/ })).toHaveTextContent(
      'Preparing 14 of 22',
    )
    const failed = screen.getByRole('row', { name: /broken\.pdf/ })
    expect(failed).toHaveTextContent('Failed')
    expect(failed).toHaveTextContent('unexpected error while ingesting')
  })

  it('links a fetched page, but not an address that is not http', async () => {
    setup({
      documents: [
        document({ kind: 'url', filename: 'a', url: 'https://example.com/a', title: 'Page A' }),
        document({ id: 'd2', kind: 'url', filename: 'b', url: 'javascript:alert(1)', title: 'B' }),
      ],
    })
    expect(await screen.findByRole('link', { name: 'Page A' })).toHaveAttribute(
      'href',
      'https://example.com/a',
    )
    expect(screen.queryByRole('link', { name: 'B' })).not.toBeInTheDocument()
  })

  it('names an untitled web page by the end of its address', async () => {
    const address = 'https://example.com/docs/compatibility.md'
    setup({ documents: [document({ kind: 'url', filename: address, url: address })] })
    const link = await screen.findByRole('link', { name: 'compatibility.md' })
    expect(link).toHaveAttribute('href', address)
    expect(link).toHaveAttribute('title', address)
    // Two pages can end alike: the delete button and its question keep the whole address.
    expect(screen.getByRole('button', { name: `Delete ${address}` })).toBeEnabled()
  })

  it('deletes a document after confirming', async () => {
    const { api, data, user } = setup({ documents: [document()] })
    api.routes['DELETE /api/documents/d1'] = () => {
      data.documents = [document({ status: 'deleting' })]
      return json(accepted, 202)
    }
    await user.click(await screen.findByRole('button', { name: 'Delete handbook.md' }))
    const dialog = screen.getByRole('dialog', { name: 'Delete handbook.md?' })
    await user.click(within(dialog).getByRole('button', { name: 'Delete document' }))

    await waitFor(() =>
      expect(screen.getByRole('row', { name: /handbook\.md/ })).toHaveTextContent('Deleting'),
    )
    expect(screen.getByRole('button', { name: 'Delete handbook.md' })).toBeDisabled()
    expect(api.made('DELETE /api/documents/d1')).toHaveLength(1)
  })
})

describe('adding a source', () => {
  it('defaults the schedule to off for a page and weekly for a sitemap and Git', async () => {
    const { schedule, form, user } = await openForm('Web page')
    expect(schedule()).toHaveValue('off')
    await user.click(within(form).getByRole('radio', { name: 'Whole site' }))
    expect(schedule()).toHaveValue('weekly')
    await user.click(within(form).getByRole('radio', { name: 'Git repository' }))
    expect(schedule()).toHaveValue('weekly')
    await user.click(within(form).getByRole('radio', { name: 'Web page' }))
    expect(schedule()).toHaveValue('off')
  })

  it('posts a web page, clears the field and says it was added', async () => {
    const { field, submit, sent, user, api } = await openForm('Web page')
    await user.type(field('Address'), ' https://example.com/guide ')
    await submit()
    await waitFor(() => expect(field('Address')).toHaveValue(''))
    expect(sent()).toEqual([{ type: 'url', url: 'https://example.com/guide', schedule: 'off' }])
    expect(screen.getByText('Source added')).toBeInTheDocument()
    await waitFor(() => expect(api.made('GET /api/projects/p1/sources').length).toBeGreaterThan(1))
  })

  it('posts a sitemap without the optional fields left empty', async () => {
    const { field, submit, sent, user } = await openForm('Whole site')
    await user.type(field('Address'), 'https://docs.example.com')
    await submit()
    await waitFor(() => expect(sent()).toHaveLength(1))
    expect(sent()).toEqual([
      { type: 'sitemap', url: 'https://docs.example.com', schedule: 'weekly' },
    ])
  })

  it('posts a sitemap with a page cap and a path prefix', async () => {
    const { form, field, schedule, submit, sent, user } = await openForm('Whole site')
    await user.type(field('Address'), 'https://docs.example.com')
    await user.type(within(form).getByRole('spinbutton', { name: /Most pages/ }), '50')
    await user.type(field(/Path prefix/), '/api/')
    await user.selectOptions(schedule(), 'daily')
    await submit()
    await waitFor(() => expect(sent()).toHaveLength(1))
    expect(sent()).toEqual([
      {
        type: 'sitemap',
        url: 'https://docs.example.com',
        schedule: 'daily',
        max_pages: 50,
        path_prefix: '/api/',
      },
    ])
  })

  it('posts a repository without the optional fields left empty', async () => {
    const { field, submit, sent, user } = await openForm('Git repository')
    await user.type(field('Repository address'), 'https://github.com/encode/httpx')
    await user.type(field(/Folders or files/), '  \n ')
    await submit()
    await waitFor(() => expect(sent()).toHaveLength(1))
    expect(sent()).toEqual([
      { type: 'git', url: 'https://github.com/encode/httpx', schedule: 'weekly' },
    ])
  })

  it('posts a repository with a ref and paths, one per line', async () => {
    const { field, submit, sent, user } = await openForm('Git repository')
    await user.type(field('Repository address'), 'https://github.com/encode/httpx')
    await user.type(field(/Branch, tag or commit/), 'v1.0')
    await user.type(field(/Folders or files/), 'docs\n\n README.md ')
    await submit()
    await waitFor(() => expect(sent()).toHaveLength(1))
    expect(sent()).toEqual([
      {
        type: 'git',
        url: 'https://github.com/encode/httpx',
        schedule: 'weekly',
        ref: 'v1.0',
        paths: ['docs', 'README.md'],
      },
    ])
  })

  it.each([
    ['', 'Enter an address.'],
    ['example.com', 'Enter a full address that starts with http:// or https://'],
    ['ftp://example.com', 'Enter a full address that starts with http:// or https://'],
  ])('does not send the address "%s"', async (value, message) => {
    const { field, submit, sent, user } = await openForm('Web page')
    if (value) await user.type(field('Address'), value)
    await submit()
    expect(field('Address')).toHaveAccessibleDescription(expect.stringContaining(message))
    expect(field('Address')).toHaveFocus()
    expect(sent()).toEqual([])
  })

  it('does not send a bad page cap or path prefix', async () => {
    const { form, field, submit, sent, user } = await openForm('Whole site')
    const pages = within(form).getByRole('spinbutton', { name: /Most pages/ })
    await user.type(field('Address'), 'https://docs.example.com')
    await user.type(pages, '0')
    await user.type(field(/Path prefix/), 'api')
    await submit()
    expect(pages).toHaveAccessibleDescription(/whole number from 1 to 1000/)
    expect(field(/Path prefix/)).toHaveAccessibleDescription(/Start the path with \//)
    expect(sent()).toEqual([])
  })

  it.each([
    [400, 'url must be a public http(s) address'],
    [409, 'this source already exists'],
  ])('shows a %i by the form and keeps the input', async (status, detail) => {
    const { form, field, submit, user } = await openForm('Web page', undefined, {
      'POST /api/projects/p1/sources': () => json({ detail }, status),
    })
    const region = within(form).getByRole('alert')
    expect(region).toBeEmptyDOMElement()
    await user.type(field('Address'), 'https://example.com/guide')
    await submit()
    await waitFor(() => expect(region).toHaveTextContent(detail))
    expect(field('Address')).toHaveValue('https://example.com/guide')
  })
})

describe('uploading a file', () => {
  const MB = 1024 * 1024
  const file = (name: string, size?: number) => {
    const made = new File(['hello'], name)
    if (size !== undefined) Object.defineProperty(made, 'size', { value: size })
    return made
  }

  async function openUpload(routes?: Routes) {
    const view = await openForm('Upload a file', undefined, routes)
    const input = () => within(view.form).getByLabelText('File')
    const send = () => view.user.click(within(view.form).getByRole('button', { name: 'Upload file' }))
    const uploads = () => view.api.made('POST /api/projects/p1/uploads')
    return { ...view, input, send, uploads }
  }

  it('offers exactly the extensions the server takes', async () => {
    const { input } = await openUpload()
    expect(input()).toHaveAttribute('accept', '.pdf,.md,.markdown,.mdx,.rst,.txt')
  })

  it.each(['a.pdf', 'B.MD', 'c.markdown', 'd.mdx', 'e.rst', 'f.txt'])(
    'sends %s as the one form field "file"',
    async (name) => {
      const { input, send, uploads, user } = await openUpload()
      const append = vi.spyOn(FormData.prototype, 'append')
      const chosen = file(name)
      await user.upload(input(), chosen)
      await send()
      expect(await screen.findByText('File uploaded')).toBeInTheDocument()
      expect(uploads()).toHaveLength(1)
      expect(uploads()[0].request.headers.get('Content-Type')).toMatch(/^multipart\/form-data/)
      expect(append.mock.calls).toEqual([['file', chosen]])
      expect(input()).toHaveValue('')
    },
  )

  it.each([
    [file('slides.docx'), 'Choose a PDF, Markdown, reStructuredText or text file'],
    [file('README'), 'Choose a PDF, Markdown, reStructuredText or text file'],
    [file('big.pdf', 25 * MB + 1), 'PDF files can be at most 25 MB'],
    [file('big.md', 5 * MB + 1), 'Text files can be at most 5 MB'],
  ])('rejects a file before sending it (%#)', async (chosen, message) => {
    const { input, send, uploads, user } = await openUpload()
    await user.upload(input(), chosen)
    await send()
    expect(input()).toHaveAccessibleDescription(expect.stringContaining(message))
    expect(uploads()).toEqual([])
  })

  it('stays busy when another file is chosen during an upload', async () => {
    const { input, send, uploads, user } = await openUpload({
      'POST /api/projects/p1/uploads': () => new Promise<Response>(() => {}),
    })
    await user.upload(input(), file('a.pdf'))
    await send()
    await user.upload(input(), file('b.pdf'))
    await send()
    expect(uploads()).toHaveLength(1)
  })

  it('asks for a file when none is chosen', async () => {
    const { input, send, uploads } = await openUpload()
    await send()
    expect(input()).toHaveAccessibleDescription(/Choose a file to upload/)
    expect(uploads()).toEqual([])
  })

  it('shows the server’s reason and keeps the file', async () => {
    const { form, input, send, user } = await openUpload({
      'POST /api/projects/p1/uploads': () => json({ detail: 'file is not a valid pdf' }, 400),
    })
    await user.upload(input(), file('a.pdf'))
    await send()
    expect(await within(form).findByText('file is not a valid pdf')).toBeInTheDocument()
    expect((input() as HTMLInputElement).files?.[0].name).toBe('a.pdf')
  })
})

describe('uploads in the lists', () => {
  it('shows an upload among the documents with its state', async () => {
    setup({ documents: [document({ status: 'embedding', progress: { done: 14, total: 22 } })] })
    const row = await screen.findByRole('row', { name: /handbook\.md/ })
    expect(row).toHaveTextContent('Uploaded file')
    expect(within(row).getByRole('progressbar')).toHaveAttribute('aria-valuenow', '14')
  })
})
