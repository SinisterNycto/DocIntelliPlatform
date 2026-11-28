import { describe, expect, it } from 'vitest'
import { closestSentence } from './closestSentence'
import { isComment, sentenceRanges } from './text'

const marked = (claim: string, passage: string) => {
  const range = closestSentence(claim, passage)
  return range && passage.slice(range.start, range.end)
}

const CLAIM = 'A 204 response is terminated by the end of the header section.'
const SUPPORT = 'A 204 response is terminated by the end of the header section; it has no content.'

describe('closestSentence', () => {
  it('marks the second of two sentences when it matches', () => {
    expect(marked(CLAIM, `The server fulfilled the request. ${SUPPORT}`)).toBe(SUPPORT)
  })

  it('returns offsets into the markdown source, past headings, lists and emphasis', () => {
    const passage = [
      'Intro paragraph about clients.',
      '',
      '- Unrelated item.',
      '- The **connection pool** is reused across `requests` made by one [client](https://x.test/a.b). Other text.',
    ].join('\n')
    expect(marked('The connection pool is reused across requests by a client.', passage)).toBe(
      'The **connection pool** is reused across `requests` made by one [client](https://x.test/a.b).',
    )
  })

  it('keeps a sentence together across hard-wrapped and quoted lines', () => {
    const passage = '> Other words here. Timeouts are enforced\n> after five seconds of inactivity.'
    expect(marked('Timeouts are enforced after five seconds.', passage)).toBe(
      'Timeouts are enforced\n> after five seconds of inactivity.',
    )
  })

  it('is not thrown off by escapes and entities', () => {
    const passage = 'Nothing here. Set max\\_connections &amp; timeouts on the transport.'
    expect(marked('Set max_connections and timeouts on the transport.', passage)).toBe(
      'Set max\\_connections &amp; timeouts on the transport.',
    )
  })

  // Each reference stands for a character that also appears literally further on.
  it.each([
    ['&lt;', 'Then x < y holds.'],
    ['&quot;', 'Then say "no" once.'],
    ['&copy;', 'Then © applies.'],
    ['&#60;', 'Then x < y holds.'],
    ['&#x3C;', 'Then x < y holds.'],
  ])('keeps offsets exact after %s', (reference, tail) => {
    const sentence = 'Timeouts are enforced strictly.'
    const passage = `Use a ${reference} b here. ${sentence} ${tail}`
    expect(marked('Timeouts are enforced strictly.', passage)).toBe(sentence)
  })

  it('covers a whole reference at either end of a sentence', () => {
    const sentence = '&quot;Timeouts are enforced strictly&quot;'
    expect(marked('Timeouts are enforced strictly.', `Nothing here. ${sentence}`)).toBe(sentence)
  })

  it('leaves an unknown reference and a bare ampersand as they are', () => {
    const sentence = 'Pools &nope; and sockets & timeouts are reused.'
    expect(marked('Pools, sockets and timeouts are reused.', `No. ${sentence}`)).toBe(sentence)
  })

  it('keeps offsets exact after escapes and in later lines', () => {
    const sentence = 'Timeouts are enforced strictly.'
    const passage = `- A \\\\ b \\< c here.  \n  ${sentence}\n  Then \\ and < again.`
    expect(marked('Timeouts are enforced strictly.', passage)).toBe(sentence)
  })

  it('finds sentences in long runs of dots quickly', () => {
    const started = performance.now()
    sentenceRanges(`${'.'.repeat(50_000)}a`)
    sentenceRanges(`${'b'.repeat(50_000)}.`)
    sentenceRanges('a. '.repeat(20_000))
    expect(performance.now() - started).toBeLessThan(1_000)
  })

  // GFM gives these text nodes no position.
  it('finds its place around a bracketed bare address', () => {
    const sentence = 'Limits are [listed at http://a.test/limits] for every client.'
    expect(marked('Limits are listed for every client.', `**Intro** here. ${sentence}`)).toBe(
      sentence,
    )
  })

  it('takes the first of two equally good sentences', () => {
    const passage = 'Pools reuse connections. Pools reuse connections!'
    expect(closestSentence('Pools reuse connections.', passage)).toEqual({ start: 0, end: 24 })
  })

  it('returns null for an unrelated claim', () => {
    expect(closestSentence('Redirects are followed by default.', SUPPORT)).toBeNull()
  })

  it('returns null when only one word is shared', () => {
    expect(closestSentence('Header names vary.', SUPPORT)).toBeNull()
  })

  it('returns null below a score of 0.3', () => {
    const claim = 'header section alpha bravo charlie delta echo'
    expect(closestSentence(claim, SUPPORT)).toBeNull()
  })

  it('returns null for an empty claim or passage', () => {
    expect(closestSentence('', SUPPORT)).toBeNull()
    expect(closestSentence(CLAIM, '')).toBeNull()
  })

  it('does not count stopwords', () => {
    expect(closestSentence('It is of the and a', 'It is of the and a.')).toBeNull()
  })

  it('returns null when the match is inside a fenced block', () => {
    const passage = `Some other prose.\n\n\`\`\`\n${CLAIM}\n\`\`\``
    expect(closestSentence(CLAIM, passage)).toBeNull()
  })

  it('returns null when the match is a table row', () => {
    const passage = [
      'Some other prose.',
      '',
      '| code | meaning |',
      '| --- | --- |',
      '| 204 | response terminated by the end of the header section |',
    ].join('\n')
    expect(closestSentence(CLAIM, passage)).toBeNull()
  })

  it('still marks prose that matches better than the code beside it', () => {
    const passage = `\`\`\`\nresponse.status_code == 204\n\`\`\`\n\n${SUPPORT}`
    expect(marked(CLAIM, passage)).toBe(SUPPORT)
  })

  it('does not split at "e.g." or in a section number', () => {
    const sentence =
      'Some methods, e.g. HEAD and OPTIONS, are described in Section 15.3.5 of the document.'
    expect(marked('HEAD and OPTIONS methods are described in Section 15.3.5.', sentence)).toBe(
      sentence,
    )
  })

  it('splits before a sentence that starts with a lowercase name', () => {
    const passage = 'The client pools connections. httpx reuses them between requests.'
    expect(marked('httpx reuses them between requests.', passage)).toBe(
      'httpx reuses them between requests.',
    )
  })
})

describe('isComment', () => {
  it('is true only when there is nothing but comments', () => {
    for (const html of ['<!-- image -->', ' <!-- a -->\n<!-- b --> ', '<!-->', '<!-- a\nb -->']) {
      expect(isComment(html), html).toBe(true)
    }
    for (const html of [
      '<!-- image --> Important warning text. <!-- end -->',
      '<!-- a --> tail',
      '<!-- open',
      '<br>',
      '',
    ]) {
      expect(isComment(html), html).toBe(false)
    }
  })
})
