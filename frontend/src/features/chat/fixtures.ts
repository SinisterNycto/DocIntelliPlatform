// Test data shared by the chat tests.
import type { Schema } from '@/api/client'

const T = '2026-11-20T10:00:00Z'

export const project = (overrides: Partial<Schema['ProjectOut']> = {}): Schema['ProjectOut'] => ({
  id: 'p1',
  name: 'HTTP project',
  description: '',
  status: 'active',
  created_at: T,
  org_id: null,
  can_manage: true,
  ...overrides,
})

export const thread = (overrides: Partial<Schema['ThreadOut']> = {}): Schema['ThreadOut'] => ({
  id: 't1',
  project_id: 'p1',
  title: 'Message bodies',
  created_at: T,
  updated_at: T,
  ...overrides,
})

export const passage = (n: number): Schema['PassageOut'] => ({
  n,
  chunk_id: `c${n}`,
  document_id: `d${n}`,
  label: `Section ${n}`,
  url: null,
  page: null,
  heading_path: ['Status Codes', `Part ${n}`],
  text: `Passage ${n} text. A 204 response cannot contain content.`,
})

export const citation = (n: number): Schema['CitationOut'] => ({
  n,
  chunk_id: `c${n}`,
  document_id: `d${n}`,
  label: `Section ${n}`,
  url: null,
  page: null,
  heading_path: [],
})

export const chunk = (
  n: number,
  overrides: Partial<Schema['ChunkOut']> = {},
): Schema['ChunkOut'] => ({
  chunk_id: `c${n}`,
  document_id: `d${n}`,
  label: `Section ${n}`,
  url: null,
  page: null,
  heading_path: ['Status Codes', `Part ${n}`],
  text: `Stored passage ${n}. A 204 response cannot contain content.`,
  active: true,
  ...overrides,
})

export const userMessage = (
  id: string,
  content: string,
  overrides: Partial<Schema['MessageOut']> = {},
): Schema['MessageOut'] => ({
  id,
  thread_id: 't1',
  role: 'user',
  content,
  citations: [],
  grounded: null,
  status: 'complete',
  error: null,
  feedback: null,
  has_trace: false,
  created_at: T,
  ...overrides,
})

export const answerMessage = (
  id: string,
  content: string,
  overrides: Partial<Schema['MessageOut']> = {},
): Schema['MessageOut'] =>
  userMessage(id, content, {
    role: 'assistant',
    grounded: false,
    has_trace: true,
    ...overrides,
  })

/** A question and its cited answer, as stored. */
export const exchange = (n = 1): Schema['MessageOut'][] => [
  userMessage(`u${n}`, `Question ${n}?`),
  answerMessage(`a${n}`, `A 204 response cannot contain content.[1] It ends early.[2]`, {
    grounded: true,
    citations: [citation(1), citation(2)],
  }),
]
