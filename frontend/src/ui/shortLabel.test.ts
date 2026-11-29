import { describe, expect, it } from 'vitest'
import { shortLabel } from './shortLabel'

describe('shortLabel', () => {
  it.each([
    [
      'https://raw.githubusercontent.com/encode/httpx/7cff5f79bc78649bbcd3fd9aa7a74c86e0f63016/docs/compatibility.md',
      'compatibility.md',
    ],
    ['https://www.example.com/guide/transports/', 'transports'],
    ['HTTP://example.com/a/b?version=2#part', 'b'],
    ['https://example.com/Getting%20Started', 'Getting Started'],
    ['https://example.com/100%', '100%'],
  ])('keeps the last part of the path of %s', (label, short) => {
    expect(shortLabel(label)).toBe(short)
  })

  it.each([
    ['https://example.com/guide/index.html', 'guide/index.html'],
    ['https://example.com/docs/README.md', 'docs/README.md'],
    ['https://example.com/index.html', 'example.com'],
  ])('says whose index %s is', (label, short) => {
    expect(shortLabel(label)).toBe(short)
  })

  it.each([
    ['https://www.example.com', 'example.com'],
    ['http://docs.example.com/', 'docs.example.com'],
    ['https://example.com/?page=2', 'example.com'],
  ])('names the host of %s, which has no path', (label, short) => {
    expect(shortLabel(label)).toBe(short)
  })

  it.each([
    'rfc9110.pdf',
    'docs/advanced/timeouts.md',
    'See https://example.com/guide',
    'https://example.com/a page about it',
    'https://',
    '',
  ])('leaves %j, which is not a web address, as it is', (label) => {
    expect(shortLabel(label)).toBe(label)
  })

  it('works without URL.canParse, which Safari before 17 does not have', () => {
    const { canParse } = URL
    URL.canParse = undefined as unknown as typeof URL.canParse
    try {
      expect(shortLabel('https://example.com/guide/transports/')).toBe('transports')
      expect(shortLabel('https://')).toBe('https://')
    } finally {
      URL.canParse = canParse
    }
  })
})
