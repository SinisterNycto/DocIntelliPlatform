import { QueryClientProvider } from '@tanstack/react-query'
import { render, screen, waitFor, within } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { MemoryRouter } from 'react-router-dom'
import { describe, expect, it, vi } from 'vitest'
import type { Schema } from '@/api/client'
import { createQueryClient } from '@/api/queries'
import { fakeApi, json, type Routes } from '@/test/fakeApi'
import { renderRoute } from '@/test/render'
import ConnectTools from './ConnectTools'

vi.mock('@/auth/provider', () => import('@/auth/provider.stub'))

const SECRET = 'dik_AbCd1234_0123456789abcdefghijklmnopqrstuvwxyzABCDEFG'

const token = (id: string, name: string, over: Partial<Schema['TokenOut']> = {}): Schema['TokenOut'] => ({
  id,
  name,
  prefix: 'dik_AbCd1234',
  created_at: '2026-11-20T10:00:00Z',
  expires_at: '2099-02-18T10:00:00Z',
  last_used_at: null,
  ...over,
})

function setup(tokens: Schema['TokenOut'][] = [], routes: Routes = {}) {
  const list = [...tokens]
  const api = fakeApi({
    'GET /api/tokens': () => json(list),
    'POST /api/tokens': (call) => {
      const { name } = call.body as { name: string }
      const made = token('t9', name, { created_at: '2026-12-02T10:00:00Z' })
      list.unshift(made)
      return json({ ...made, token: SECRET }, 201)
    },
    'DELETE /api/tokens/t1': () => {
      list.shift()
      return new Response(null, { status: 204 })
    },
    ...routes,
  })
  const view = renderRoute('/app/tools')
  return { ...view, api, list, user: userEvent.setup() }
}

const nameField = () => screen.findByRole('textbox', { name: 'Name' })
async function create(user: ReturnType<typeof userEvent.setup>, name = 'My laptop') {
  await user.type(await nameField(), name)
  await user.click(screen.getByRole('button', { name: 'Create token' }))
}

describe('Connect tools page', () => {
  it('says what a connected tool can see', async () => {
    setup()
    expect(
      await screen.findByText('Anything a connected tool reads is sent to that tool and the model it uses.'),
    ).toBeInTheDocument()
  })

  it('shows skeletons while the tokens load', async () => {
    fakeApi({ 'GET /api/tokens': () => new Promise<Response>(() => {}) })
    renderRoute('/app/tools')
    expect(await screen.findByText('Loading tokens')).toBeInTheDocument()
    expect(screen.queryByText('No tokens yet')).not.toBeInTheDocument()
  })

  it('has an empty state', async () => {
    setup([])
    expect(await screen.findByText('No tokens yet')).toBeInTheDocument()
    expect(screen.queryByRole('list', { name: 'Your tokens' })).not.toBeInTheDocument()
  })

  it('says when the tokens could not be read, and tries again', async () => {
    let fail = true
    const { user } = setup([], {
      'GET /api/tokens': () => (fail ? json({ detail: 'x' }, 500) : json([token('t1', 'Laptop')])),
    })
    expect(await screen.findByText('The server had a problem', {}, { timeout: 3000 })).toBeInTheDocument()
    fail = false
    await user.click(screen.getByRole('button', { name: 'Try again' }))
    expect(await screen.findByText('Laptop')).toBeInTheDocument()
  })

  it('lists each token with its expiry and last use', async () => {
    setup([
      token('t1', 'Laptop', { last_used_at: '2026-12-01T09:00:00Z' }),
      token('t2', 'Old one', { expires_at: '2026-01-15T00:00:00Z' }),
    ])
    const rows = within(await screen.findByRole('list', { name: 'Your tokens' })).getAllByRole(
      'listitem',
    )
    expect(rows).toHaveLength(2)
    expect(rows[0]).toHaveTextContent('Laptop')
    expect(rows[0]).toHaveTextContent('dik_AbCd1234')
    expect(rows[0]).toHaveTextContent(/Expires/)
    expect(rows[0]).toHaveTextContent(/Last used .*2026/)
    expect(rows[0]).not.toHaveTextContent('Never used')
    expect(rows[1]).toHaveTextContent('Never used')
    expect(rows[1]).toHaveTextContent(/Expired .*2026/)
  })

  it('is a place in the rail', async () => {
    setup()
    const rail = await screen.findByRole('navigation', { name: 'Workspace' })
    expect(within(rail).getByRole('link', { name: 'Connect tools' })).toHaveAttribute(
      'aria-current',
      'page',
    )
  })

  it('asks for a name, and offers 30 days, 90 days (the default) and a year', async () => {
    const { user, api } = setup()
    await user.click(await screen.findByRole('button', { name: 'Create token' }))
    expect(await screen.findByText('Give the token a name.')).toBeInTheDocument()
    expect(api.made('POST /api/tokens')).toHaveLength(0)
    const expiry = screen.getByRole('combobox', { name: 'Expires' })
    expect(expiry).toHaveValue('90')
    expect(within(expiry).getAllByRole('option').map((o) => o.textContent)).toEqual([
      '30 days',
      '90 days',
      '1 year',
    ])
  })

  it('creates a token and shows it once, with the command to connect', async () => {
    const { user, api } = setup()
    await user.selectOptions(await screen.findByRole('combobox', { name: 'Expires' }), '365')
    await create(user)

    expect(api.made('POST /api/tokens')[0].body).toEqual({ name: 'My laptop', expires_in_days: 365 })
    const panel = await screen.findByRole('region', { name: 'Your new token' })
    expect(within(panel).getByText(SECRET)).toBeInTheDocument()
    expect(panel).toHaveTextContent('shown only once')
    // The command, with the API's address and the exact MCP path.
    expect(
      within(panel).getByText(
        `claude mcp add --transport http docintelli http://localhost:8000/mcp --header "Authorization: Bearer ${SECRET}"`,
      ),
    ).toBeInTheDocument()
    // The new token joins the list, which never holds the secret.
    const list = await screen.findByRole('list', { name: 'Your tokens' })
    expect(within(list).getByText('My laptop')).toBeInTheDocument()
    expect(list).not.toHaveTextContent(SECRET)
  })

  it('hides the form while a new token is on screen, so a second token cannot replace it unseen', async () => {
    const { user } = setup()
    await create(user)
    expect(await screen.findByText(SECRET)).toBeInTheDocument()
    expect(screen.queryByRole('textbox', { name: 'Name' })).not.toBeInTheDocument()
    expect(screen.queryByRole('button', { name: 'Create token' })).not.toBeInTheDocument()

    await user.click(screen.getByRole('button', { name: 'Done' }))

    // The form is back, and empty.
    expect(await screen.findByRole('textbox', { name: 'Name' })).toHaveValue('')
    expect(screen.getByRole('button', { name: 'Create token' })).toBeInTheDocument()
  })

  it('copies the token and the command', async () => {
    const { user } = setup()
    await create(user)
    const panel = await screen.findByRole('region', { name: 'Your new token' })
    await user.click(within(panel).getByRole('button', { name: 'Copy token' }))
    expect(await navigator.clipboard.readText()).toBe(SECRET)
    expect(await within(panel).findByText('Copied')).toBeInTheDocument()
    await user.click(within(panel).getByRole('button', { name: 'Copy command' }))
    expect(await navigator.clipboard.readText()).toContain('claude mcp add --transport http')
  })

  it('does not keep the token anywhere but on the page, and it is gone after leaving', async () => {
    const setItem = vi.spyOn(Storage.prototype, 'setItem')
    const { user, router } = setup([], { 'GET /api/projects': () => json([]) })
    await create(user)
    await screen.findByRole('region', { name: 'Your new token' })
    expect(JSON.stringify(setItem.mock.calls)).not.toContain(SECRET)
    expect(window.location.href).not.toContain(SECRET)
    expect(router.state.location.pathname + router.state.location.search).not.toContain('dik_')

    const rail = screen.getByRole('navigation', { name: 'Workspace' })
    await user.click(within(rail).getByRole('link', { name: 'Projects' }))
    await waitFor(() => expect(router.state.location.pathname).toBe('/app'))
    // Projects has its own rail.
    await screen.findByText('No projects yet')
    const next = screen.getByRole('navigation', { name: 'Workspace' })
    await user.click(within(next).getByRole('link', { name: 'Connect tools' }))
    await screen.findByRole('list', { name: 'Your tokens' })
    expect(screen.queryByRole('region', { name: 'Your new token' })).not.toBeInTheDocument()
    expect(document.body).not.toHaveTextContent(SECRET)
    setItem.mockRestore()
  })

  it('never puts the token in the query cache', async () => {
    fakeApi({
      'GET /api/tokens': () => json([]),
      'POST /api/tokens': () => json({ ...token('t9', 'Cached?'), token: SECRET }, 201),
    })
    const client = createQueryClient()
    const user = userEvent.setup()
    render(
      <QueryClientProvider client={client}>
        <MemoryRouter>
          <ConnectTools />
        </MemoryRouter>
      </QueryClientProvider>,
    )
    await create(user, 'Cached?')
    await screen.findByRole('region', { name: 'Your new token' })
    const held = JSON.stringify([
      client.getQueryCache().getAll().map((q) => q.state.data),
      client.getMutationCache().getAll().map((m) => [m.state.data, m.state.variables]),
    ])
    expect(held).not.toContain(SECRET)
  })

  it('lets go of the token when "Done" is pressed', async () => {
    const { user } = setup()
    await create(user)
    await user.click(await screen.findByRole('button', { name: 'Done' }))
    expect(screen.queryByRole('region', { name: 'Your new token' })).not.toBeInTheDocument()
    expect(document.body).not.toHaveTextContent(SECRET)
  })

  it('says why a token could not be made', async () => {
    const { user } = setup([], {
      'POST /api/tokens': () => json({ detail: 'You already have 10 active tokens.' }, 409),
    })
    await create(user)
    expect(await screen.findByText('You already have 10 active tokens.')).toBeInTheDocument()
    expect(screen.queryByRole('region', { name: 'Your new token' })).not.toBeInTheDocument()
    // What was typed stays.
    expect(screen.getByRole('textbox', { name: 'Name' })).toHaveValue('My laptop')
  })

  it('asks before revoking, and only then does it', async () => {
    const { user, api } = setup([token('t1', 'Laptop'), token('t2', 'Desktop')])
    await user.click(await screen.findByRole('button', { name: 'Revoke Laptop' }))
    const dialog = screen.getByRole('dialog', { name: 'Revoke Laptop?' })
    await user.click(within(dialog).getByRole('button', { name: 'Cancel' }))
    expect(api.made('DELETE /api/tokens/t1')).toHaveLength(0)
    expect(screen.queryByRole('dialog')).not.toBeInTheDocument()

    await user.click(screen.getByRole('button', { name: 'Revoke Laptop' }))
    await user.click(
      within(screen.getByRole('dialog', { name: 'Revoke Laptop?' })).getByRole('button', {
        name: 'Revoke token',
      }),
    )
    await waitFor(() => expect(api.made('DELETE /api/tokens/t1')).toHaveLength(1))
    await waitFor(() => expect(screen.queryByText('Laptop')).not.toBeInTheDocument())
    expect(screen.getByText('Desktop')).toBeInTheDocument()
  })
})
