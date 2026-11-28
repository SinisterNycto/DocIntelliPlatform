import { screen, waitFor, within } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { describe, expect, it, vi } from 'vitest'
import type { Schema } from '@/api/client'
import { fakeApi, json, type Routes } from '@/test/fakeApi'
import { renderRoute } from '@/test/render'

vi.mock('@/auth/provider', () => import('@/auth/provider.stub'))

const project = (id: string, name: string, description = ''): Schema['ProjectOut'] => ({
  id,
  name,
  description,
  status: 'active',
  created_at: '2026-11-20T10:00:00Z',
})

const http = project('p1', 'HTTP project', 'RFC 9110 and httpx')

function setup(projects: Schema['ProjectOut'][] = [], routes: Routes = {}) {
  const list = [...projects]
  const api = fakeApi({
    'GET /api/projects': () => json(list),
    ...routes,
  })
  const view = renderRoute('/app')
  return { ...view, api, list, user: userEvent.setup() }
}

const form = () => screen.getByRole('form', { name: 'New project' })
const nameField = () => screen.getByRole('textbox', { name: 'Name' })
const descriptionField = () => screen.getByRole('textbox', { name: /Description/ })
const create = () => screen.getByRole('button', { name: 'Create project' })

describe('Projects page', () => {
  it('shows skeletons while the projects load', async () => {
    fakeApi({ 'GET /api/projects': () => new Promise<Response>(() => {}) })
    renderRoute('/app')
    expect(await screen.findByText('Loading projects')).toBeInTheDocument()
    expect(screen.queryByText('No projects yet')).not.toBeInTheDocument()
  })

  it('has a header with the account button', async () => {
    setup()
    const header = await screen.findByRole('banner')
    expect(within(header).getByRole('link', { name: 'DocIntelli' })).toHaveAttribute('href', '/app')
    expect(within(header).getByText('Test user')).toBeInTheDocument()
  })

  it('says there are no projects and offers to create one', async () => {
    const { user } = setup()
    expect(await screen.findByRole('heading', { name: 'No projects yet' })).toBeInTheDocument()
    await user.click(screen.getByRole('button', { name: 'Create a project' }))
    expect(nameField()).toHaveFocus()
  })

  it('lists each project with links to its chat and sources', async () => {
    setup([http, project('p2', 'Handbook')])
    expect(await screen.findByRole('link', { name: 'HTTP project' })).toHaveAttribute(
      'href',
      '/app/p/p1',
    )
    expect(screen.getByText('RFC 9110 and httpx')).toBeInTheDocument()
    expect(screen.getByRole('link', { name: 'Sources of Handbook' })).toHaveAttribute(
      'href',
      '/app/p/p2/sources',
    )
    expect(screen.queryByText('No projects yet')).not.toBeInTheDocument()
  })

  it('names the failure and loads again on request', async () => {
    const { api, user } = setup([], {
      'GET /api/projects': () => json({ detail: 'slow down' }, 429, { 'Retry-After': '3' }),
    })
    expect(await screen.findByText('Too many requests')).toBeInTheDocument()
    expect(screen.queryByText('No projects yet')).not.toBeInTheDocument()
    api.routes['GET /api/projects'] = () => json([http])
    await user.click(screen.getByRole('button', { name: 'Try again' }))
    expect(await screen.findByRole('link', { name: 'HTTP project' })).toBeInTheDocument()
  })

  it('creates a project and goes to its sources', async () => {
    const { api, router, user } = setup([], {
      'POST /api/projects': () => json(project('p9', 'Docs'), 201),
    })
    await screen.findByText('No projects yet')
    await user.type(nameField(), '  Docs  ')
    await user.type(descriptionField(), 'Team notes')
    await user.click(create())

    await waitFor(() => expect(router.state.location.pathname).toBe('/app/p/p9/sources'))
    expect(api.made('POST /api/projects').map((c) => c.body)).toEqual([
      { name: 'Docs', description: 'Team notes' },
    ])
  })

  it('requires a name and caps the lengths', async () => {
    const { api, user } = setup()
    await screen.findByText('No projects yet')
    expect(nameField()).toBeRequired()
    expect(nameField()).toHaveAttribute('maxlength', '100')
    expect(descriptionField()).toHaveAttribute('maxlength', '500')

    await user.type(nameField(), '   ')
    await user.click(create())
    expect(nameField()).toHaveAccessibleDescription(/Give the project a name/)
    expect(nameField()).toHaveFocus()
    expect(api.made('POST /api/projects')).toEqual([])
  })

  it('shows the project limit next to the form and keeps what was typed', async () => {
    const { user } = setup([http], {
      'POST /api/projects': () => json({ detail: 'project limit reached' }, 403),
    })
    await screen.findByRole('link', { name: 'HTTP project' })
    // The live region is there before anything goes wrong, so it is announced.
    const region = within(form()).getByRole('alert')
    expect(region).toBeEmptyDOMElement()

    await user.type(nameField(), 'One too many')
    await user.click(create())
    await waitFor(() => expect(region).toHaveTextContent('project limit reached'))
    expect(nameField()).toHaveValue('One too many')
  })

  it('asks before deleting, naming the project', async () => {
    const { api, user } = setup([http])
    await user.click(await screen.findByRole('button', { name: 'Delete HTTP project' }))
    const dialog = screen.getByRole('dialog', { name: 'Delete HTTP project?' })
    expect(dialog).toHaveTextContent(/sources, documents and chats/)
    await user.click(within(dialog).getByRole('button', { name: 'Cancel' }))
    expect(screen.queryByRole('dialog', { name: 'Delete HTTP project?' })).not.toBeInTheDocument()
    expect(api.made('DELETE /api/projects/p1')).toEqual([])
  })

  it('deletes the project, says so and moves focus to the heading', async () => {
    const { api, list, user } = setup([http])
    api.routes['DELETE /api/projects/p1'] = () => {
      list.splice(0, 1)
      return json({ status: 'accepted', message: 'project deletion started' }, 202)
    }
    await user.click(await screen.findByRole('button', { name: 'Delete HTTP project' }))
    await user.click(screen.getByRole('button', { name: 'Delete project' }))

    expect(await screen.findByText('No projects yet')).toBeInTheDocument()
    expect(api.made('DELETE /api/projects/p1')).toHaveLength(1)
    expect(screen.queryByRole('dialog', { name: 'Delete HTTP project?' })).not.toBeInTheDocument()
    expect(screen.getByText('Deleted HTTP project')).toBeInTheDocument()
    expect(screen.getByRole('heading', { level: 1, name: 'Projects' })).toHaveFocus()
  })

  it('shows a failed delete in the dialog', async () => {
    const { user } = setup([http], {
      'DELETE /api/projects/p1': () => json({ detail: 'project not found' }, 404),
    })
    await user.click(await screen.findByRole('button', { name: 'Delete HTTP project' }))
    const dialog = screen.getByRole('dialog', { name: 'Delete HTTP project?' })
    await user.click(within(dialog).getByRole('button', { name: 'Delete project' }))
    await waitFor(() =>
      expect(within(dialog).getByRole('alert')).toHaveTextContent('project not found'),
    )
  })

  it('closes while a delete is still running, and reports its failure on the page', async () => {
    let answer: (response: Response) => void = () => {}
    const { user } = setup([http], {
      'DELETE /api/projects/p1': () => new Promise<Response>((resolve) => (answer = resolve)),
    })
    await user.click(await screen.findByRole('button', { name: 'Delete HTTP project' }))
    await user.click(screen.getByRole('button', { name: 'Delete project' }))
    await user.keyboard('{Escape}')
    expect(screen.queryByRole('dialog', { name: 'Delete HTTP project?' })).not.toBeInTheDocument()

    answer(json({ detail: 'project not found' }, 404))
    expect(await screen.findByText("Couldn't delete HTTP project")).toBeInTheDocument()
  })
})
