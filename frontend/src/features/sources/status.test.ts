import { describe, expect, it } from 'vitest'
import { document, source } from './fixtures'
import { isWorking, sourceName, statusText, STATUS_LABEL, syncErrorText } from './status'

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
      'Embedding 14 of 22',
    )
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
