import { screen, waitFor, within } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { describe, expect, it, vi } from 'vitest'
import type { Schema } from '@/api/client'
import { fakeApi, json, type Routes } from '@/test/fakeApi'
import { renderRoute } from '@/test/render'

vi.mock('@/auth/provider', () => import('@/auth/provider.stub'))

// The stub knows this person as "Test user".
const ME = 'e2e-stub-token-user'

const entry = (
  id: string,
  action: string,
  label: string,
  user_id = ME,
  at = '2026-12-01T09:30:00Z',
): Schema['AuditEntryOut'] => ({
  id,
  user_id,
  action: action as Schema['AuditEntryOut']['action'],
  target_id: `x-${id}`,
  project_id: null,
  label,
  at,
})

function setup(page: Schema['AuditPage'] | null = { items: [], next_cursor: null }, routes: Routes = {}) {
  const api = fakeApi({
    ...(page ? { 'GET /api/audit': () => json(page) } : {}),
    ...routes,
  })
  const view = renderRoute('/app/activity')
  return { ...view, api, user: userEvent.setup() }
}

const items = () => within(screen.getByRole('list', { name: 'Activity' })).getAllByRole('listitem')

describe('Activity page', () => {
  it('shows skeletons while it loads', async () => {
    fakeApi({ 'GET /api/audit': () => new Promise<Response>(() => {}) })
    renderRoute('/app/activity')
    expect(await screen.findByText('Loading activity')).toBeInTheDocument()
  })

  it('has an empty state', async () => {
    setup({ items: [], next_cursor: null })
    expect(await screen.findByText('No activity yet')).toBeInTheDocument()
  })

  it('says when it could not be read, and tries again', async () => {
    let fail = true
    const { user } = setup(null, {
      'GET /api/audit': () =>
        fail ? json({ detail: 'x' }, 500) : json({ items: [entry('a', 'project.create', 'Docs')], next_cursor: null }),
    })
    expect(await screen.findByText('The server had a problem', {}, { timeout: 3000 })).toBeInTheDocument()
    fail = false
    await user.click(screen.getByRole('button', { name: 'Try again' }))
    expect(await screen.findByText(/created the project/)).toBeInTheDocument()
  })

  it('reads each entry as a sentence, with a name or "Former member"', async () => {
    setup({
      items: [
        entry('1', 'source.delete', 'docs.example.com'),
        entry('2', 'project.create', 'Handbook', 'user_gone'),
        entry('3', 'source.create', 'https://example.com/a', ME),
        entry('4', 'source.update', 'https://example.com/a'),
        entry('5', 'source.sync', 'https://example.com/a'),
        entry('6', 'project.delete', 'Old docs'),
        entry('7', 'document.upload', 'guide.pdf'),
        entry('8', 'document.delete', 'guide.pdf'),
        entry('9', 'token.create', 'Laptop'),
        entry('10', 'token.revoke', 'Laptop'),
      ],
      next_cursor: null,
    })
    await screen.findByRole('list', { name: 'Activity' })
    const text = items().map((li) => li.textContent ?? '')
    expect(text[0]).toContain('Test user deleted the source docs.example.com')
    expect(text[1]).toContain('Former member created the project Handbook')
    expect(text[2]).toContain('Test user added the source https://example.com/a')
    expect(text[3]).toContain('changed the source')
    expect(text[4]).toContain('synced the source')
    expect(text[5]).toContain('deleted the project Old docs')
    expect(text[6]).toContain('uploaded the file guide.pdf')
    expect(text[7]).toContain('deleted the file guide.pdf')
    expect(text[8]).toContain('created the token Laptop')
    expect(text[9]).toContain('revoked the token Laptop')
    // When it happened.
    expect(within(items()[0]).getByText(/2026/)).toBeInTheDocument()
  })

  it('shows a name it does not know how to put in a sentence, as text', async () => {
    setup({ items: [entry('1', 'project.create', '<b>x</b>'), entry('2', 'thing.explode', 'Boom')], next_cursor: null })
    await screen.findByRole('list', { name: 'Activity' })
    expect(items()[0]).toHaveTextContent('<b>x</b>')
    expect(items()[1]).toHaveTextContent('Boom')
  })

  it('loads more', async () => {
    const calls: (string | null)[] = []
    const { user } = setup(null, {
      'GET /api/audit': (call) => {
        const cursor = new URL(call.request.url).searchParams.get('cursor')
        calls.push(cursor)
        return json(
          cursor
            ? { items: [entry('3', 'project.delete', 'Older')], next_cursor: null }
            : {
                items: [entry('1', 'project.create', 'Newest'), entry('2', 'project.create', 'Newer')],
                next_cursor: 'c2',
              },
        )
      },
    })
    await screen.findByRole('list', { name: 'Activity' })
    expect(items()).toHaveLength(2)
    await user.click(screen.getByRole('button', { name: 'Load more' }))
    await waitFor(() => expect(items()).toHaveLength(3))
    expect(calls).toEqual([null, 'c2'])
    expect(items()[2]).toHaveTextContent('Older')
    expect(screen.queryByRole('button', { name: 'Load more' })).not.toBeInTheDocument()
  })

  it('says so when more could not be loaded, and keeps what it has', async () => {
    let fail = true
    const { user } = setup(null, {
      'GET /api/audit': (call) => {
        if (new URL(call.request.url).searchParams.get('cursor')) {
          return fail ? json({ detail: 'x' }, 500) : json({ items: [entry('3', 'project.delete', 'Older')], next_cursor: null })
        }
        return json({ items: [entry('1', 'project.create', 'Newest')], next_cursor: 'c2' })
      },
    })
    await screen.findByRole('list', { name: 'Activity' })
    await user.click(screen.getByRole('button', { name: 'Load more' }))
    expect(await screen.findByText("Couldn't load more", {}, { timeout: 3000 })).toBeInTheDocument()
    expect(items()).toHaveLength(1)
    fail = false
    await user.click(screen.getByRole('button', { name: 'Load more' }))
    await waitFor(() => expect(items()).toHaveLength(2))
  })

  it('is in the rail for a personal workspace', async () => {
    setup()
    const rail = await screen.findByRole('navigation', { name: 'Workspace' })
    expect(await within(rail).findByRole('link', { name: 'Activity' })).toHaveAttribute(
      'aria-current',
      'page',
    )
  })

  describe('in an organization', () => {
    const org = (can_manage: boolean): Routes => ({
      'GET /api/workspace': () => json({ org_id: 'org_1', can_manage }),
    })

    it('is for admins: link shown, entries listed', async () => {
      window.localStorage.setItem('stub.workspace', 'admin')
      setup({ items: [entry('1', 'project.create', 'Docs')], next_cursor: null }, org(true))
      const rail = await screen.findByRole('navigation', { name: 'Workspace' })
      expect(await within(rail).findByRole('link', { name: 'Activity' })).toBeInTheDocument()
      expect(await screen.findByRole('list', { name: 'Activity' })).toBeInTheDocument()
    })

    it('shows a member no link, and says the page is for admins without asking for it', async () => {
      window.localStorage.setItem('stub.workspace', 'member')
      const { api } = setup({ items: [entry('1', 'project.create', 'Docs')], next_cursor: null }, org(false))
      expect(await screen.findByText('Only admins can see activity')).toBeInTheDocument()
      const rail = screen.getByRole('navigation', { name: 'Workspace' })
      expect(within(rail).queryByRole('link', { name: 'Activity' })).not.toBeInTheDocument()
      expect(within(rail).getByRole('link', { name: 'Connect tools' })).toBeInTheDocument()
      expect(screen.queryByRole('list', { name: 'Activity' })).not.toBeInTheDocument()
      expect(api.made('GET /api/audit')).toHaveLength(0)
    })

    it('shows no link while it does not yet know what the person may do', async () => {
      fakeApi({ 'GET /api/workspace': () => new Promise<Response>(() => {}) })
      renderRoute('/app/tools')
      const rail = await screen.findByRole('navigation', { name: 'Workspace' })
      expect(within(rail).queryByRole('link', { name: 'Activity' })).not.toBeInTheDocument()
    })
  })
})
