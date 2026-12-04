import { screen, waitFor } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { describe, expect, it, vi } from 'vitest'
import type { Schema } from '@/api/client'
import { project } from '@/features/chat/fixtures'
import { fakeApi, json, type Routes } from '@/test/fakeApi'
import { renderRoute } from '@/test/render'
import { SAMPLE_PROJECT, SAMPLE_SOURCE } from './sample'

vi.mock('@/auth/provider', () => import('@/auth/provider.stub'))

const made = project({ id: 'p9', ...SAMPLE_PROJECT })

function setup(projects: Schema['ProjectOut'][] = [], routes: Routes = {}) {
  const list = [...projects]
  const api = fakeApi({
    'GET /api/projects': () => json(list),
    'POST /api/projects': () => {
      list.push(made)
      return json(made, 201)
    },
    'POST /api/projects/p9/sources': () => json({}, 201),
    'GET /api/projects/p9': () => json(made),
    'GET /api/projects/p9/sources': () => json([]),
    'GET /api/projects/p9/documents': () => json([]),
    ...routes,
  })
  const view = renderRoute('/app')
  return { ...view, api, user: userEvent.setup() }
}

const sampleButton = () => screen.findByRole('button', { name: 'Try it with sample docs' })

describe('Try it with sample docs', () => {
  it('is offered beside "Create a project" in an empty workspace', async () => {
    setup()
    expect(await sampleButton()).toBeInTheDocument()
    expect(screen.getByRole('button', { name: 'Create a project' })).toBeInTheDocument()
  })

  it('is not offered once there are projects', async () => {
    setup([project()])
    await screen.findByRole('link', { name: 'HTTP project' })
    expect(screen.queryByRole('button', { name: 'Try it with sample docs' })).not.toBeInTheDocument()
  })

  it('is not offered to someone who cannot create projects', async () => {
    setup([], { 'GET /api/workspace': () => json({ org_id: 'org_1', can_manage: false }) })
    expect(await screen.findByText(/An admin has to create one/)).toBeInTheDocument()
    expect(screen.queryByRole('button', { name: 'Try it with sample docs' })).not.toBeInTheDocument()
  })

  it('creates the project, adds the HTTPX source and opens its sources', async () => {
    const { api, router, user } = setup()
    await user.click(await sampleButton())

    await waitFor(() => expect(router.state.location.pathname).toBe('/app/p/p9/sources'))
    expect(api.made('POST /api/projects').map((c) => c.body)).toEqual([SAMPLE_PROJECT])
    expect(api.made('POST /api/projects/p9/sources').map((c) => c.body)).toEqual([SAMPLE_SOURCE])
    const order = api.calls.map((c) => `${c.method} ${c.path}`).filter((k) => k.startsWith('POST'))
    expect(order).toEqual(['POST /api/projects', 'POST /api/projects/p9/sources'])
  })

  it('makes one project however quickly it is pressed again', async () => {
    let answer: (response: Response) => void = () => {}
    const { api, user } = setup([], {
      'POST /api/projects': () => new Promise<Response>((resolve) => (answer = resolve)),
    })
    const button = await sampleButton()
    await user.click(button)
    await user.click(button)
    expect(button).toHaveAttribute('aria-disabled', 'true')
    answer(json(made, 201))
    await waitFor(() => expect(api.made('POST /api/projects/p9/sources')).toHaveLength(1))
    expect(api.made('POST /api/projects')).toHaveLength(1)
  })

  it('still opens the project when the source is refused, and says why there', async () => {
    const { router, user } = setup([], {
      'POST /api/projects/p9/sources': () => json({ detail: 'document limit reached' }, 403),
    })
    await user.click(await sampleButton())

    await waitFor(() => expect(router.state.location.pathname).toBe('/app/p/p9/sources'))
    expect(await screen.findByText("Couldn't add the sample docs")).toBeInTheDocument()
    expect(screen.getByText('document limit reached')).toBeInTheDocument()
    // Said once: a reload of the page does not say it again.
    expect(router.state.location.state).toBeNull()
  })

  it('stays on the page and says why when the project is refused', async () => {
    const { api, router, user } = setup([], {
      'POST /api/projects': () => json({ detail: 'project limit reached' }, 403),
    })
    await user.click(await sampleButton())

    expect(await screen.findByText("Couldn't add the sample docs")).toBeInTheDocument()
    expect(screen.getByText('project limit reached')).toBeInTheDocument()
    expect(router.state.location.pathname).toBe('/app')
    expect(api.made('POST /api/projects/p9/sources')).toEqual([])
  })
})
