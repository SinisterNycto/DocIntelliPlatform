import { describe, expect, it, vi } from 'vitest'

// The public landing page renders some of these components: they must not load the client or Clerk.
vi.mock('@clerk/clerk-react', () => {
  throw new Error('evidence components must not load Clerk')
})
vi.mock('@/api/client', () => {
  throw new Error('evidence components must not load the API client')
})
vi.mock('@/api/queries', () => {
  throw new Error('evidence components must not load the queries')
})

describe('evidence components', () => {
  it('load without the API client, the queries or Clerk', async () => {
    await expect(
      Promise.all([
        import('./AnswerText'),
        import('./ExhibitList'),
        import('./ExhibitSheet'),
        import('./Passage'),
        import('./markers'),
        import('./closestSentence'),
        import('./TracePanel'),
      ]),
    ).resolves.toHaveLength(7)
  })
})
