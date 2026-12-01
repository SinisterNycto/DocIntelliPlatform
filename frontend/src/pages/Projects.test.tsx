import { screen, waitFor, within } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { describe, expect, it, vi } from 'vitest'
import type { Schema } from '@/api/client'
import { fakeApi, json, type Routes } from '@/test/fakeApi'
import { renderRoute } from '@/test/render'
import { screenWidth } from '@/test/screen'

vi.mock('@/auth/provider', () => import('@/auth/provider.stub'))

const project = (id: string, name: string, description = ''): Schema['ProjectOut'] => ({
  id,
  name,
  description,
  status: 'active',
  created_at: '2026-11-20T10:00:00Z',
  org_id: null,
  can_manage: true,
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
// The page's own button; a tile after the cards does the same.
const newProject = () => screen.getAllByRole('button', { name: 'New project' })[0]
const dialog = () => screen.queryByRole('dialog', { name: 'New project' })

describe('Projects page', () => {
  it('shows skeletons while the projects load', async () => {
    fakeApi({ 'GET /api/projects': () => new Promise<Response>(() => {}) })
    renderRoute('/app')
    expect(await screen.findByText('Loading projects')).toBeInTheDocument()
    expect(screen.queryByText('No projects yet')).not.toBeInTheDocument()
  })

  it('has a side rail with the account button, and no links to a project it has not chosen', async () => {
    setup([http])
    const rail = await screen.findByRole('navigation', { name: 'Workspace' })
    expect(within(rail).getByRole('link', { name: 'DocIntelli' })).toHaveAttribute('href', '/app')
    expect(within(rail).getByRole('link', { name: 'Projects' })).toHaveAttribute(
      'aria-current',
      'page',
    )
    expect(within(rail).getByText('Test user')).toBeInTheDocument()
    expect(within(rail).queryByRole('link', { name: 'Chat' })).not.toBeInTheDocument()
    expect(within(rail).queryByRole('link', { name: 'Sources' })).not.toBeInTheDocument()
    expect(within(rail).queryByRole('combobox')).not.toBeInTheDocument()
  })

  it('puts the rail in a drawer on a phone', async () => {
    screenWidth(390)
    const { user } = setup([http])
    const menu = await screen.findByRole('button', { name: 'Menu' })
    expect(screen.queryByRole('navigation', { name: 'Workspace' })).not.toBeInTheDocument()
    expect(screen.getByText('Test user')).toBeInTheDocument()
    await user.click(menu)
    const drawer = screen.getByRole('dialog', { name: 'Menu' })
    expect(within(drawer).getByRole('link', { name: 'Projects' })).toBeInTheDocument()
    expect(within(drawer).getByRole('button', { name: 'Close' })).toHaveFocus()
    await user.keyboard('{Escape}')
    expect(screen.queryByRole('dialog')).not.toBeInTheDocument()
    expect(menu).toHaveFocus()
  })

  it('opens the form in a dialog from the button and from the tile', async () => {
    const { api, user } = setup([http])
    await screen.findByRole('link', { name: 'HTTP project' })
    expect(screen.queryByRole('form', { name: 'New project' })).not.toBeInTheDocument()
    const openers = screen.getAllByRole('button', { name: 'New project' })
    expect(openers).toHaveLength(2)
    for (const opener of openers) {
      await user.click(opener)
      expect(dialog()).toBeInTheDocument()
      expect(nameField()).toHaveFocus()
      await user.click(screen.getByRole('button', { name: 'Cancel' }))
      expect(dialog()).not.toBeInTheDocument()
    }
    expect(api.made('POST /api/projects')).toEqual([])
  })

  it('reports a creation that failed after the dialog was closed, on the page', async () => {
    let answer: (response: Response) => void = () => {}
    const { user } = setup([http], {
      'POST /api/projects': () => new Promise<Response>((resolve) => (answer = resolve)),
    })
    await screen.findByRole('link', { name: 'HTTP project' })
    await user.click(newProject())
    await user.type(nameField(), 'Docs')
    await user.click(create())
    await user.keyboard('{Escape}')
    expect(dialog()).not.toBeInTheDocument()

    answer(json({ detail: 'project limit reached' }, 403))
    expect(await screen.findByText("Couldn't create Docs")).toBeInTheDocument()
  })

  it('does not move the reader who closed the dialog before the project was made', async () => {
    let answer: (response: Response) => void = () => {}
    const { api, list, router, user } = setup([http], {
      'POST /api/projects': () => new Promise<Response>((resolve) => (answer = resolve)),
    })
    await screen.findByRole('link', { name: 'HTTP project' })
    await user.click(newProject())
    await user.type(nameField(), 'Docs')
    await user.click(create())
    await user.keyboard('{Escape}')

    list.push(project('p9', 'Docs'))
    answer(json(project('p9', 'Docs'), 201))
    expect(await screen.findByRole('link', { name: 'Docs' })).toBeInTheDocument()
    expect(router.state.location.pathname).toBe('/app')
    expect(api.made('POST /api/projects')).toHaveLength(1)
  })

  it('says there are no projects and offers to create one', async () => {
    const { user } = setup()
    expect(await screen.findByRole('heading', { name: 'No projects yet' })).toBeInTheDocument()
    await user.click(screen.getByRole('button', { name: 'Create a project' }))
    expect(nameField()).toHaveFocus()
    // Nothing to put a tile after.
    await user.click(screen.getByRole('button', { name: 'Cancel' }))
    expect(screen.getAllByRole('button', { name: 'New project' })).toHaveLength(1)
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
    await user.click(newProject())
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
    await user.click(newProject())
    expect(nameField()).toBeRequired()
    expect(nameField()).toHaveAttribute('maxlength', '100')
    expect(descriptionField()).toHaveAttribute('maxlength', '500')

    await user.type(nameField(), '   ')
    await user.click(create())
    expect(nameField()).toHaveAccessibleDescription(/Give the project a name/)
    expect(nameField()).toHaveFocus()
    expect(api.made('POST /api/projects')).toEqual([])
  })

  it('shows the project limit in the dialog, next to the form and keeps what was typed', async () => {
    const { user } = setup([http], {
      'POST /api/projects': () => json({ detail: 'project limit reached' }, 403),
    })
    await screen.findByRole('link', { name: 'HTTP project' })
    await user.click(newProject())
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

describe('Projects page in a workspace', () => {
  const orgProject = (id: string, name: string, can_manage: boolean) => ({
    ...project(id, name),
    org_id: 'org_1',
    can_manage,
  })
  const noneOf = (name: string | RegExp) => screen.queryAllByRole('button', { name })

  function inWorkspace(
    role: 'admin' | 'member',
    projects: Schema['ProjectOut'][],
    can_manage = role === 'admin',
  ) {
    window.localStorage.setItem('stub.workspace', role)
    return setup(projects, {
      'GET /api/workspace': () => json({ org_id: 'org_1', can_manage }),
    })
  }

  it('shows an admin every action', async () => {
    inWorkspace('admin', [orgProject('p1', 'Handbook', true)])
    await screen.findByRole('link', { name: 'Handbook' })
    expect(await screen.findAllByRole('button', { name: 'New project' })).not.toHaveLength(0)
    expect(screen.getByRole('button', { name: 'Delete Handbook' })).toBeInTheDocument()
  })

  it('shows a member the projects but no way to create or delete one', async () => {
    inWorkspace('member', [orgProject('p1', 'Handbook', false)])
    await screen.findByRole('link', { name: 'Handbook' })
    // Both answers are in: the workspace is read as well.
    await waitFor(() => expect(screen.getByRole('link', { name: 'Sources of Handbook' })).toBeVisible())
    expect(noneOf('New project')).toHaveLength(0)
    expect(noneOf('Create a project')).toHaveLength(0)
    expect(noneOf(/^Delete /)).toHaveLength(0)
    expect(screen.getByRole('link', { name: 'Handbook' })).toHaveAttribute('href', '/app/p/p1')
  })

  it('tells a member of an empty workspace that an admin has to create a project', async () => {
    inWorkspace('member', [])
    expect(await screen.findByText(/An admin has to create one/)).toBeInTheDocument()
    expect(noneOf('New project')).toHaveLength(0)
    expect(noneOf('Create a project')).toHaveLength(0)
  })

  it('offers an admin of an empty workspace to create a project', async () => {
    inWorkspace('admin', [])
    expect(await screen.findByRole('button', { name: 'Create a project' })).toBeInTheDocument()
    expect(screen.queryByText(/An admin has to create one/)).not.toBeInTheDocument()
  })

  it('hides the create button while it is not known whether the workspace allows it', async () => {
    fakeApi({
      'GET /api/projects': () => json([]),
      'GET /api/workspace': () => new Promise<Response>(() => {}),
    })
    renderRoute('/app')
    expect(await screen.findByText('No projects yet')).toBeInTheDocument()
    expect(noneOf(/New project|Create a project/)).toHaveLength(0)
  })

  it('has the workspace switcher in the rail', async () => {
    setup([http])
    const rail = await screen.findByRole('navigation', { name: 'Workspace' })
    expect(within(rail).getByRole('group', { name: 'Switch workspace' })).toBeInTheDocument()
  })

  it('has the switcher in the page header on a phone, and not in the drawer', async () => {
    screenWidth(390)
    const { user } = setup([http])
    const header = (await screen.findByRole('heading', { level: 1, name: 'Projects' }))
      .parentElement!.parentElement!
    expect(within(header).getByRole('group', { name: 'Switch workspace' })).toBeInTheDocument()
    await user.click(screen.getByRole('button', { name: 'Menu' }))
    const drawer = screen.getByRole('dialog', { name: 'Menu' })
    expect(within(drawer).queryByRole('group', { name: 'Switch workspace' })).not.toBeInTheDocument()
  })
})
