// The sample project: the HTTPX documentation at a fixed commit, so the first questions
// always have an answer.
import type { Schema } from '@/api/client'
import type { Message } from '@/ui/Announcement'

export const SAMPLE_PROJECT: Schema['ProjectCreate'] = {
  name: 'HTTPX docs (sample)',
  description: 'The HTTPX documentation, added as an example. Delete it any time.',
}

export const SAMPLE_SOURCE: Schema['GitSourceCreate'] = {
  type: 'git',
  url: 'https://github.com/encode/httpx',
  ref: '7cff5f79bc78649bbcd3fd9aa7a74c86e0f63016',
  paths: ['docs'],
  max_files: 200,
  schedule: 'off',
}

/** Each is answered by a page of the docs folder at that commit. */
export const SAMPLE_QUESTIONS: string[] = [
  'How do I set a timeout on requests?',
  'Why use a Client instead of httpx.get?',
  'How do I retry failed connections?',
]

/** What went wrong in adding the sample, as a message's title. */
export const SAMPLE_FAILED = "Couldn't add the sample docs"

/** Sent along to the project's Sources page when its source was not added. */
export type SampleState = { notice: Message }

const withoutGit = (url: string) => url.replace(/\.git$/, '')

/** Whether a source is the sample's repository at the sample's commit. */
export function isSampleSource({ config }: Schema['SourceOut']): boolean {
  return (
    config.type === 'git' &&
    withoutGit(config.url) === withoutGit(SAMPLE_SOURCE.url) &&
    config.ref === SAMPLE_SOURCE.ref
  )
}
