// Test data shared by the chat tests.
import type { Schema } from '@/api/client'

const T = '2026-11-20T10:00:00Z'

export const project = (overrides: Partial<Schema['ProjectOut']> = {}): Schema['ProjectOut'] => ({
  id: 'p1',
  name: 'HTTP project',
  description: '',
  status: 'active',
  created_at: T,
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

const candidate = (
  n: number,
  overrides: Partial<Schema['TraceCandidateOut']> = {},
): Schema['TraceCandidateOut'] => ({
  chunk_id: `c${n}`,
  document_id: `d${n}`,
  label: `Section ${n}`,
  dense_rank: n,
  lexical_rank: n + 1,
  fused_score: 0.0325,
  rerank_score: 8.414,
  final_rank: n,
  ...overrides,
})

/** A hybrid, reranked trace: two passages used, one not. */
export const trace = (overrides: Partial<Schema['TraceOut']> = {}): Schema['TraceOut'] => ({
  message_id: 'a1',
  query: 'Which status codes forbid a body?',
  retrieval_mode: 'hybrid',
  created_at: T,
  timings: {
    condense: 0.2,
    embed: 38.4,
    dense: 212,
    lexical: 41,
    fuse: 0.4,
    fetch: 9.6,
    rerank: 999.7,
    ttft: 8460,
    total: 12310,
  },
  candidates: [
    candidate(1),
    candidate(2, { lexical_rank: null, rerank_score: -3.2 }),
    candidate(3, { final_rank: null, dense_rank: null, fused_score: null, rerank_score: null }),
  ],
  models: { llm: 'llama3.1:8b', embedder: 'minilm-l6-v2', reranker: 'ms-marco-MiniLM-L-6-v2' },
  tokens: { input: 1830, output: 212 },
  ...overrides,
})
