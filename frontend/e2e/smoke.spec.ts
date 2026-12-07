// One pass through the product against a faked API, and a check that the public pages need
// none. The answer is a real recorded run (src/demo/runs.json), sent as one response body, so
// this does not cover how a reply looks while it is still arriving.
import { readFileSync } from 'node:fs'
import { expect, test as base, type Route } from '@playwright/test'
import type { components } from '../src/api/schema.d.ts'
import { API_URL } from '../playwright.config.ts'

type Schema = components['schemas']
type Recorded = {
  id: string
  question: string
  events: { event: string; data: unknown }[]
  trace: Schema['TraceOut']
}

const runs: Recorded[] = JSON.parse(
  readFileSync(new URL('../src/demo/runs.json', import.meta.url), 'utf8'),
)
const run = runs.find((r) => r.id === 'cited')!
const dataOf = <T>(name: string) => run.events.find((e) => e.event === name)!.data as T
const retrieval = dataOf<Schema['RetrievalEvent']>('retrieval')
const cited = dataOf<Schema['CitationsEvent']>('citations')
const sse = run.events
  .map(({ event, data }) => `event: ${event}\ndata: ${JSON.stringify(data)}\n\n`)
  .join('')

const NOW = '2026-11-29T06:43:00Z'
// What the faked API hands out once; the test checks it is shown once and not kept.
const SECRET_TOKEN = 'dik_Ab12Cd34_e2eSecretNotARealTokenAAAAAAAAAAAAAAAAAAAA'
const PAGE_URL = cited.citations[0].url!

const project: Schema['ProjectOut'] = {
  id: 'p1',
  name: 'httpx docs',
  description: '',
  status: 'active',
  created_at: NOW,
  org_id: null,
  can_manage: true,
}

const thread: Schema['ThreadOut'] = {
  id: retrieval.thread_id,
  project_id: project.id,
  title: run.question,
  created_at: NOW,
  updated_at: NOW,
}

const messages: Schema['MessageOut'][] = [
  {
    id: retrieval.user_message_id,
    thread_id: thread.id,
    role: 'user',
    content: run.question,
    status: 'complete',
    citations: [],
    has_trace: false,
    created_at: NOW,
  },
  {
    id: retrieval.message_id,
    thread_id: thread.id,
    role: 'assistant',
    content: cited.content,
    status: 'complete',
    grounded: true,
    citations: cited.citations,
    has_trace: true,
    created_at: NOW,
  },
]

function source(synced: boolean): Schema['SourceOut'] {
  return {
    id: 's1',
    project_id: project.id,
    type: 'url',
    config: { type: 'url', url: PAGE_URL },
    created_at: NOW,
    sync: {
      schedule: 'off',
      status: synced ? 'idle' : 'running',
      last_synced_at: synced ? NOW : null,
      next_sync_at: null,
      error: null,
      stats: { found: 1, queued: 0, unchanged: 0, removed: 0, skipped_quota: 0, failed: 0 },
    },
    documents: { total: 1, ready: synced ? 1 : 0, working: synced ? 0 : 1, failed: 0 },
  }
}

function document(synced: boolean): Schema['DocumentOut'] {
  return {
    id: cited.citations[0].document_id,
    project_id: project.id,
    source_id: 's1',
    kind: 'url',
    filename: 'quickstart.md',
    url: PAGE_URL,
    title: null,
    status: synced ? 'ready' : 'embedding',
    progress: synced ? { done: 0, total: 0 } : { done: 14, total: 22 },
    chunk_count: synced ? 22 : 0,
    created_at: NOW,
    updated_at: NOW,
  }
}

/** The few endpoints the flow needs, with just enough memory to behave like the API. */
function fakeApi() {
  const state = { created: false, added: false, synced: false, thread: false, asked: false, turns: 1 }
  // What the API says about the active workspace and its one project.
  const workspace = { org_id: null as string | null, can_manage: true }
  const sent: Record<string, unknown> = {}
  // Access tokens made so far, and what the activity list says.
  const tokens: Schema['TokenOut'][] = []
  const audit: Schema['AuditEntryOut'][] = [
    {
      id: 'a1',
      user_id: 'e2e-stub-token-user',
      action: 'source.delete',
      target_id: 's0',
      project_id: null,
      label: 'docs.example.com',
      at: NOW,
    },
    {
      id: 'a2',
      user_id: 'user_who_left',
      action: 'project.create',
      target_id: 'p0',
      project_id: null,
      label: 'Old handbook',
      at: NOW,
    },
  ]
  const json = (route: Route, body: unknown, status = 200) =>
    route.fulfill({ status, json: body, headers: { 'access-control-allow-origin': '*' } })
  const projectPath = `/api/projects/${project.id}`
  const messagesPath = `/api/threads/${thread.id}/messages`
  const page = <T>(items: T[]) => ({ items, next_cursor: null })

  const endpoints: Record<string, (route: Route) => Promise<void>> = {
    'GET /api/workspace': (route) => json(route, workspace),
    'GET /api/projects': (route) =>
      json(route, state.created ? [{ ...project, ...workspace }] : []),
    'POST /api/projects': (route) => {
      state.created = true
      sent.project = route.request().postDataJSON()
      return json(route, project, 201)
    },
    'GET /api/tokens': (route) => json(route, tokens),
    'POST /api/tokens': (route) => {
      const body = route.request().postDataJSON() as Schema['TokenCreate']
      sent.token = body
      const made: Schema['TokenOut'] = {
        id: 't1',
        name: body.name,
        prefix: 'dik_Ab12Cd34',
        created_at: NOW,
        expires_at: '2027-03-01T06:43:00Z',
        last_used_at: null,
      }
      tokens.unshift(made)
      return json(route, { ...made, token: SECRET_TOKEN }, 201)
    },
    'DELETE /api/tokens/t1': (route) => {
      tokens.length = 0
      return route.fulfill({ status: 204, headers: { 'access-control-allow-origin': '*' } })
    },
    'GET /api/audit': (route) => json(route, page(audit)),
    [`GET ${projectPath}`]: (route) => json(route, { ...project, ...workspace }),
    [`GET ${projectPath}/sources`]: (route) =>
      json(route, state.added ? [source(state.synced)] : []),
    [`POST ${projectPath}/sources`]: (route) => {
      state.added = true
      sent.source = route.request().postDataJSON()
      return json(route, source(false), 201)
    },
    [`GET ${projectPath}/documents`]: (route) =>
      json(route, state.added ? [document(state.synced)] : []),
    [`GET ${projectPath}/threads`]: (route) => json(route, page(state.thread ? [thread] : [])),
    [`POST ${projectPath}/threads`]: (route) => {
      state.thread = true
      return json(route, thread, 201)
    },
    [`GET ${messagesPath}`]: (route) => {
      const history = Array.from({ length: state.turns }, (_, turn) =>
        messages.map((m) => (turn ? { ...m, id: `${m.id}-${turn}` } : m)),
      ).flat()
      return json(route, page(state.asked ? history : []))
    },
    [`POST ${messagesPath}`]: (route) => {
      state.asked = true
      sent.question = route.request().postDataJSON()
      return route.fulfill({
        contentType: 'text/event-stream',
        body: sse,
        headers: { 'access-control-allow-origin': '*' },
      })
    },
  }

  // A stored answer fetches its passage; none is needed here, so each is "not found".
  for (const { chunk_id } of cited.citations) {
    endpoints[`GET /api/chunks/${encodeURIComponent(chunk_id)}`] = (route) =>
      json(route, { detail: 'Not found' }, 404)
  }

  return {
    endpoints,
    sent,
    finishSync: () => void (state.synced = true),
    /** The conversation already holds this many answered questions. */
    alreadyAsked: (turns: number) => {
      state.thread = true
      state.asked = true
      state.turns = turns
    },
    /** The project already exists in a shared workspace the person is a member of. */
    asMember: () => {
      workspace.org_id = 'org_member'
      workspace.can_manage = false
      state.created = true
      state.added = true
      state.synced = true
    },
  }
}

type Network = ReturnType<typeof fakeApi> & {
  /** Every request for the API, wherever it was sent. */
  apiCalls: string[]
}

// Every request of every test goes through here. Anything that is neither a file of the built
// app nor a faked endpoint is stopped, and fails the test.
const test = base.extend<{ network: Network }>({
  network: [
    async ({ context, page, baseURL }, provide) => {
      const api = fakeApi()
      const apiCalls: string[] = []
      const unexpected: string[] = []
      const errors: string[] = []
      page.on('pageerror', (error) => errors.push(error.message))

      await context.route('**/*', (route) => {
        const request = route.request()
        const { origin, pathname } = new URL(request.url())
        const isApi = origin === API_URL || pathname.startsWith('/api/')
        const call = `${request.method()} ${pathname}`
        if (isApi) apiCalls.push(call)
        if (origin === baseURL && !isApi) return route.continue()
        // The one public endpoint: the app checks the backend is awake, without a token.
        if (origin === API_URL && call === 'GET /api/health') {
          if (!request.headers().authorization) {
            return route.fulfill({
              json: { status: 'ok' },
              headers: { 'access-control-allow-origin': '*' },
            })
          }
          unexpected.push(`${call} with a token`)
        } else if (origin === API_URL && Object.hasOwn(api.endpoints, call)) {
          const token = request.headers().authorization
          if (token === 'Bearer e2e-stub-token') return api.endpoints[call](route)
          unexpected.push(`${call} without the signed-in token`)
        } else {
          unexpected.push(`${request.method()} ${request.url()}`)
        }
        return route.abort()
      })

      await provide({ ...api, apiCalls })

      expect(unexpected, 'requests that nothing faked').toEqual([])
      expect(errors, 'uncaught errors in the page').toEqual([])
    },
    { auto: true },
  ],
})

test('add a source, ask, and read the passage behind the answer', async ({ page, network }) => {
  await page.goto('/app')
  const rail = page.getByRole('navigation', { name: 'Workspace' })
  await expect(rail.getByRole('link', { name: 'Projects' })).toHaveAttribute('aria-current', 'page')
  await page.getByRole('button', { name: 'New project' }).first().click()
  await page.getByLabel('Name').fill(project.name)
  await page.getByRole('button', { name: 'Create project' }).click()
  await expect(page).toHaveURL(`/app/p/${project.id}/sources`)

  await page.getByLabel('Address').fill(PAGE_URL)
  await page.getByRole('button', { name: 'Add source' }).click()
  const row = page.getByRole('table', { name: 'Documents' }).getByRole('row', {
    name: /quickstart\.md/,
  })
  await expect(row).toContainText('Preparing 14 of 22')
  const sourceRow = page.getByRole('list', { name: 'Sources' }).getByRole('listitem')
  await expect(sourceRow).toContainText('Reading')
  // Only now does the fake finish, so "Ready" can only come from the page asking again.
  network.finishSync()
  await expect(row).toContainText('Ready', { timeout: 10_000 })
  await expect(sourceRow).toContainText('Ready', { timeout: 10_000 })
  expect(network.sent.project).toEqual({ name: project.name, description: '' })
  expect(network.sent.source).toEqual({ type: 'url', url: PAGE_URL, schedule: 'off' })

  await page.getByRole('link', { name: 'Ask a question' }).click()
  await page.getByLabel('Your question').fill(run.question)
  await page.getByRole('button', { name: 'Send' }).click()
  await expect(page).toHaveURL(`/app/p/${project.id}/t/${thread.id}`)

  const answer = page.getByRole('article', { name: run.question })
  const cites = answer.getByRole('list', { name: 'Sources cited' }).getByRole('listitem')
  await expect(cites).toHaveCount(2)
  await expect(answer).not.toContainText('No source cited')
  await expect(answer).toContainText('redirect following enabled by default')
  expect(network.sent.question).toEqual({ content: run.question })

  // The passage page opens on source 1 by itself, so go to the other one first.
  const sheet = page.getByRole('region', { name: 'Evidence' })
  const marker = (n: number) =>
    answer.getByRole('button', { name: `Source ${n}`, exact: true }).first()
  await marker(2).click()
  await expect(sheet.getByRole('heading', { name: 'Source 2 · quickstart.md' })).toBeVisible()
  await marker(1).click()
  await expect(sheet.getByRole('heading', { name: 'Source 1 · compatibility.md' })).toBeVisible()
  await expect(sheet.getByRole('tabpanel')).toContainText('does not follow redirects by default')
  await expect(sheet.locator('mark').first()).toBeVisible()
  expect((await sheet.locator('mark').allTextContents()).join('')).toContain(
    'not follow redirects by default',
  )
  await expect(sheet).toContainText('Closest matching sentence marked')
  await expect(page.getByText(/exhibit/i)).toHaveCount(0)
})

test('the landing page asks the API for nothing', async ({ page, network }) => {
  await page.goto('/')
  await expect(
    page.getByRole('heading', { level: 1, name: 'Ask your docs. See the source.' }),
  ).toBeVisible()
  const sheet = page.getByRole('region', { name: 'Evidence' })
  await expect(sheet.locator('mark').first()).toBeVisible()
  await page.getByRole('button', { name: 'Source 2', exact: true }).first().click()
  await expect(sheet.getByRole('heading', { level: 2 })).toContainText('quickstart.md')
  // The thread from the number to the sentence is drawn on a wide screen.
  await expect(page.locator('svg.thread path')).toBeAttached()
  await page.waitForLoadState('networkidle')

  expect(network.apiCalls).toEqual([])
})

test('a member of an organization reads, and is offered nothing to change', async ({
  page,
  network,
}) => {
  network.asMember()
  await page.addInitScript("window.localStorage.setItem('stub.workspace', 'member')")
  await page.goto('/app')
  await expect(page.getByRole('link', { name: project.name, exact: true })).toBeVisible()
  await expect(page.getByRole('button', { name: /New project/ })).toHaveCount(0)
  await expect(page.getByRole('button', { name: /^Delete / })).toHaveCount(0)

  await page.getByRole('link', { name: `Sources of ${project.name}` }).click()
  await expect(page.getByRole('list', { name: 'Sources' }).getByRole('listitem')).toBeVisible()
  await expect(page.getByRole('form', { name: 'Add a source' })).toHaveCount(0)
  await expect(page.getByRole('button', { name: /^(More for|Delete) / })).toHaveCount(0)

  // Switching workspace goes back to Projects.
  await page
    .getByRole('navigation', { name: 'Workspace' })
    .getByRole('button', { name: 'Personal account' })
    .click()
  await expect(page).toHaveURL('/app')
})

test('connect a tool: the token is shown once, and the change shows up in Activity', async ({
  page,
  network,
}) => {
  await page.goto('/app')
  const rail = page.getByRole('navigation', { name: 'Workspace' })
  await rail.getByRole('link', { name: 'Connect tools' }).click()
  await expect(page).toHaveURL('/app/tools')
  await expect(
    page.getByText('Anything a connected tool reads is sent to that tool and the model it uses.'),
  ).toBeVisible()
  await expect(page.getByText('No tokens yet')).toBeVisible()

  await page.getByLabel('Name').fill('Work laptop')
  await page.getByLabel('Expires').selectOption({ label: '1 year' })
  await page.getByRole('button', { name: 'Create token' }).click()
  expect(network.sent.token).toEqual({ name: 'Work laptop', expires_in_days: 365 })
  const panel = page.getByRole('region', { name: 'Your new token' })
  await expect(panel).toContainText(SECRET_TOKEN)
  await expect(panel).toContainText(`${API_URL}/mcp --header "Authorization: Bearer`)
  await expect(page.getByRole('list', { name: 'Your tokens' })).toContainText('Work laptop')
  // The token is on the page and nowhere else.
  const stored = await page.evaluate(() => JSON.stringify([{ ...localStorage }, { ...sessionStorage }]))
  expect(stored).not.toContain(SECRET_TOKEN)
  expect(page.url()).not.toContain(SECRET_TOKEN)

  // Away and back: it cannot be shown again.
  await rail.getByRole('link', { name: 'Activity' }).click()
  const log = page.getByRole('list', { name: 'Activity' })
  await expect(log).toContainText('Test user deleted the source docs.example.com')
  await expect(log).toContainText('Former member created the project Old handbook')
  await page
    .getByRole('navigation', { name: 'Workspace' })
    .getByRole('link', { name: 'Connect tools' })
    .click()
  await expect(page.getByRole('list', { name: 'Your tokens' })).toContainText('Work laptop')
  await expect(page.getByRole('region', { name: 'Your new token' })).toHaveCount(0)
  await expect(page.getByText(SECRET_TOKEN)).toHaveCount(0)

  await page.getByRole('button', { name: 'Revoke Work laptop' }).click()
  await page.getByRole('dialog', { name: 'Revoke Work laptop?' }).getByRole('button', { name: 'Revoke token' }).click()
  await expect(page.getByText('No tokens yet')).toBeVisible()
})

test('a member of an organization can connect a tool but does not see Activity', async ({
  page,
  network,
}) => {
  network.asMember()
  await page.addInitScript("window.localStorage.setItem('stub.workspace', 'member')")
  await page.goto('/app/tools')
  const rail = page.getByRole('navigation', { name: 'Workspace' })
  await expect(rail.getByRole('link', { name: 'Connect tools' })).toBeVisible()
  await expect(rail.getByRole('link', { name: 'Projects' })).toBeVisible()
  await expect(rail.getByRole('link', { name: 'Activity' })).toHaveCount(0)

  await page.goto('/app/activity')
  await expect(page.getByText('Only admins can see activity')).toBeVisible()
  expect(network.apiCalls).not.toContain('GET /api/audit')
})

test('a long conversation scrolls inside the chat, not the whole page', async ({
  page,
  network,
}) => {
  network.asMember()
  network.alreadyAsked(6)
  await page.goto(`/app/p/${project.id}/t/${thread.id}`)
  await expect(page.getByRole('list', { name: 'Sources cited' })).toHaveCount(6)

  const chat = page.getByTestId('thread-scroll')
  expect(await chat.evaluate((el) => el.scrollHeight - el.clientHeight)).toBeGreaterThan(0)
  expect(await page.evaluate('document.documentElement.scrollHeight - window.innerHeight')).toBe(0)
})
