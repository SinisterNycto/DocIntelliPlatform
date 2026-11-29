import { describe, expect, it } from 'vitest'
import { claimBefore } from './markers'

describe('claimBefore', () => {
  it('is the sentence that carries the marker, without markers', () => {
    const answer = 'First thing. A 204 response has no content [1]. Last thing [2].'
    expect(claimBefore(answer, 1)).toBe('A 204 response has no content.')
    expect(claimBefore(answer, 2)).toBe('Last thing.')
  })

  it('gives a marker after the full stop to the sentence before it', () => {
    const answer = 'It ends with the header section. [1] The server uses it often. [2]'
    expect(claimBefore(answer, 1)).toBe('It ends with the header section.')
    expect(claimBefore(answer, 2)).toBe('The server uses it often.')
  })

  it('reads grouped and adjacent markers', () => {
    expect(claimBefore('One. Two [1, 3].', 3)).toBe('Two.')
    expect(claimBefore('One. Two.[1][3] Three.', 3)).toBe('Two.')
  })

  it('ignores code and markers glued to a word', () => {
    const answer = 'Use `y[1]` or arr[1] here.\n\n```\nx = [1]\n```\n\nThe real claim [1].'
    expect(claimBefore(answer, 1)).toBe('The real claim.')
  })

  it('keeps inline code and unglued text of the sentence', () => {
    expect(claimBefore('Call `client.get` with arr[0] now [1].', 1)).toBe(
      'Call client.get with arr[0] now.',
    )
  })

  it('falls back to the text before a marker that stands alone', () => {
    const answer = 'Create a client first.\n\n```\nhttpx.Client()\n```\n\n[1]'
    expect(claimBefore(answer, 1)).toBe('Create a client first.')
  })

  it('takes the sentence after markers that lead the answer', () => {
    const answer = '[2], [3]\n\nThe default timeout is 5 seconds. You can disable it.'
    expect(claimBefore(answer, 2)).toBe('The default timeout is 5 seconds.')
    expect(claimBefore(answer, 3)).toBe('The default timeout is 5 seconds.')
  })

  it('is empty for markers with no sentence on either side', () => {
    expect(claimBefore('[1]', 1)).toBe('')
    expect(claimBefore('[1], [2].', 2)).toBe('')
  })

  it('reads list items and table rows one at a time', () => {
    expect(claimBefore('- GET is safe [1]\n- POST is not [2]', 2)).toBe('POST is not')
    expect(claimBefore('| a | b |\n| - | - |\n| 204 | no body [1] |', 1)).toBe('204 no body')
  })

  it('reads "[1]: ..." as prose, like the rendered answer does', () => {
    expect(claimBefore('The pool is reused [1].\n\n[1]: x', 1)).toBe('The pool is reused.')
  })

  it('is empty when the answer has no such marker', () => {
    expect(claimBefore('Nothing cited here.', 1)).toBe('')
    expect(claimBefore('', 1)).toBe('')
  })
})
