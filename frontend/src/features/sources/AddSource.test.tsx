import { screen, within } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { describe, expect, it, vi } from 'vitest'
import type { Schema } from '@/api/client'
import { fakeApi, json, type Routes } from '@/test/fakeApi'
import { renderRoute } from '@/test/render'

vi.mock('@/auth/provider', () => import('@/auth/provider.stub'))

const HOSTED_NOTICE =
  "On this hosted demo, your documents are stored on the demo server and passages are sent to Google's Gemini to write answers. Run DocIntelli yourself to keep them private."

const project: Schema['ProjectOut'] = {
  id: 'p1',
  name: 'HTTP project',
  description: '',
  status: 'active',
  created_at: '2026-11-20T10:00:00Z',
  org_id: null,
  can_manage: true,
}

function setup(workspace: Routes[string]) {
  fakeApi({
    'GET /api/workspace': workspace,
    'GET /api/projects': () => json([project]),
    'GET /api/projects/p1': () => json(project),
    'GET /api/projects/p1/sources': () => json([]),
    'GET /api/projects/p1/documents': () => json([]),
  })
  renderRoute('/app/p/p1/sources')
  return userEvent.setup()
}

const workspace = (hosted_mode: boolean) => () =>
  json({ org_id: null, can_manage: true, hosted_mode })

describe('AddSource hosted notice', () => {
  it('says where documents go on the hosted demo, for a source and for an upload', async () => {
    const user = setup(workspace(true))
    const form = await screen.findByRole('form', { name: 'Add a source' })
    expect(await within(form).findByText(HOSTED_NOTICE)).toBeInTheDocument()

    await user.click(within(form).getByRole('radio', { name: 'Upload a file' }))
    expect(within(form).getByRole('button', { name: 'Upload file' })).toBeInTheDocument()
    expect(within(form).getByText(HOSTED_NOTICE)).toBeInTheDocument()
  })

  it('says nothing about the hosted demo when the app is not hosted', async () => {
    const user = setup(workspace(false))
    const form = await screen.findByRole('form', { name: 'Add a source' })
    // The workspace has answered once the rail offers Activity (shown to a manager only).
    const rail = screen.getByRole('navigation', { name: 'Workspace' })
    await within(rail).findByRole('link', { name: 'Activity' })
    expect(within(form).queryByText(HOSTED_NOTICE)).not.toBeInTheDocument()

    await user.click(within(form).getByRole('radio', { name: 'Upload a file' }))
    expect(within(form).getByRole('button', { name: 'Upload file' })).toBeInTheDocument()
    expect(within(form).queryByText(HOSTED_NOTICE)).not.toBeInTheDocument()
  })

  it('says nothing while the workspace is loading', async () => {
    setup(() => new Promise<Response>(() => {}))
    const form = await screen.findByRole('form', { name: 'Add a source' })
    expect(within(form).queryByText(HOSTED_NOTICE)).not.toBeInTheDocument()
  })
})
