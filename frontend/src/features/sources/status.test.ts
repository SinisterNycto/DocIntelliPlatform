import { describe, expect, it } from 'vitest'
import { document, source } from './fixtures'
import {
  isWorking,
  sourceName,
  sourceState,
  statusText,
  STATUS_LABEL,
  syncErrorText,
} from './status'

describe('isWorking', () => {
  it.each([
    ['nothing at all', [], [], false],
    ['an idle source and a ready document', [source()], [document()], false],
    ['a failed source and a failed document', [source({ sync: { status: 'failed' } })], [document({ status: 'failed' })], false],
    ['a queued source', [source({ sync: { status: 'queued' } })], [], true],
    ['a running source', [source({ sync: { status: 'running' } })], [document()], true],
    ['a queued document', [], [document({ status: 'queued' })], true],
    ['a fetching document', [], [document({ status: 'fetching' })], true],
    ['a parsing document', [], [document({ status: 'parsing' })], true],
    ['an embedding document', [], [document(), document({ status: 'embedding' })], true],
    ['an indexing document', [source()], [document({ status: 'indexing' })], true],
    ['a document being deleted', [], [document({ status: 'deleting' })], true],
    // The documents list can be older than the sources list that counts them.
    ['a source that counts unfinished documents', [source({ documents: { working: 2 } })], [], true],
  ])('%s', (_name, sources, documents, expected) => {
    expect(isWorking(sources, documents)).toBe(expected)
  })
})

describe('statusText', () => {
  it('shows progress while there is something to count', () => {
    expect(statusText(document({ status: 'embedding', progress: { done: 14, total: 22 } }))).toBe(
      'Preparing 14 of 22',
    )
  })

  it('names every step in plain words', () => {
    expect(Object.values(STATUS_LABEL).join(' ')).not.toMatch(/embed|index|pars|fetch/i)
  })

  it('is the plain label without progress, and once finished', () => {
    expect(statusText(document({ status: 'queued' }))).toBe('Queued')
    expect(statusText(document({ status: 'ready', progress: { done: 22, total: 22 } }))).toBe('Ready')
    expect(statusText(document({ status: 'failed', progress: { done: 3, total: 22 } }))).toBe('Failed')
  })

  it('has a label for every status', () => {
    expect(Object.keys(STATUS_LABEL).sort()).toEqual(
      ['deleting', 'embedding', 'failed', 'fetching', 'indexing', 'parsing', 'queued', 'ready'],
    )
  })
})

describe('syncErrorText', () => {
  it.each([
    ['removal_skipped', /Nothing was removed/],
    ['no_documents', /No documents were found/],
    ['partial_discovery', /Some documents may be missing/],
    ['transient', /kept failing/],
    ['robots_unavailable', /robots\.txt/],
    ['stuck', /stopped responding/],
    ['enqueue_failed', /could not be started/],
    ['internal', /Something went wrong/],
  ])('puts %s in plain words', (code, text) => {
    expect(syncErrorText(code, 'xyz: detail')).toMatch(text)
    expect(syncErrorText(code, 'xyz: detail')).not.toContain('xyz')
  })

  it.each(['sitemap_not_found', 'something_new', 'constructor'])(
    'uses the message for %s',
    (code) => {
      expect(syncErrorText(code, 'the sitemap could not be read')).toBe(
        'the sitemap could not be read',
      )
    },
  )
})

describe('sourceName', () => {
  it('is the address without the scheme and a trailing slash', () => {
    expect(sourceName(source({ config: { type: 'url', url: 'https://example.com/' } }))).toBe(
      'example.com',
    )
    expect(sourceName(source())).toBe('example.com/guide')
  })
})

describe('sourceState', () => {
  const never = { last_synced_at: null }
  it.each([
    ['a queued sync', source({ sync: { status: 'queued' } }), 'Queued', 'busy'],
    ['a running sync', source({ sync: { status: 'running' } }), 'Reading', 'busy'],
    ['unfinished documents', source({ documents: { total: 3, ready: 1, working: 2 } }), 'Reading', 'busy'],
    ['a failed sync', source({ sync: { status: 'failed' } }), 'Failed', 'failed'],
    ['only failed documents', source({ documents: { total: 2, ready: 0, failed: 2 } }), 'Failed', 'failed'],
    ['never synced', source({ sync: never, documents: { total: 0, ready: 0 } }), 'Not synced yet', 'idle'],
    ['nothing found', source({ documents: { total: 0, ready: 0 } }), 'Empty', 'idle'],
    ['read', source(), 'Ready', 'ok'],
  ] as const)('shows %s', (_name, of, label, tone) => {
    expect(sourceState(of)).toMatchObject({ label, tone })
  })

  it('counts progress only while reading something that can be counted', () => {
    const reading = source({ documents: { total: 23, ready: 14, working: 9 } })
    expect(sourceState(reading).progress).toEqual({ done: 14, total: 23 })
    expect(sourceState(source()).progress).toBeNull()
    expect(
      sourceState(source({ sync: { status: 'running' }, documents: { total: 0, ready: 0 } }))
        .progress,
    ).toBeNull()
  })
})
