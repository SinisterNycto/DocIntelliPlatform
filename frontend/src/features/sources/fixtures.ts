// Test data shared by the sources tests.
import type { Schema } from '@/api/client'

const T = '2026-11-20T10:00:00Z'

type SourceOverrides = Partial<Omit<Schema['SourceOut'], 'sync' | 'documents'>> & {
  sync?: Partial<Schema['SyncOut']>
  documents?: Partial<Schema['DocumentCounts']>
}

export function source({ sync, documents, ...rest }: SourceOverrides = {}): Schema['SourceOut'] {
  return {
    id: 's1',
    project_id: 'p1',
    type: 'url',
    config: { type: 'url', url: 'https://example.com/guide' },
    created_at: T,
    ...rest,
    sync: {
      schedule: 'off',
      status: 'idle',
      last_synced_at: T,
      next_sync_at: null,
      error: null,
      stats: { found: 1, queued: 0, unchanged: 0, removed: 0, skipped_quota: 0, failed: 0 },
      ...sync,
    },
    documents: { total: 1, ready: 1, working: 0, failed: 0, ...documents },
  }
}

export function document(overrides: Partial<Schema['DocumentOut']> = {}): Schema['DocumentOut'] {
  return {
    id: 'd1',
    project_id: 'p1',
    source_id: null,
    kind: 'upload',
    filename: 'handbook.md',
    url: null,
    title: null,
    status: 'ready',
    progress: { done: 0, total: 0 },
    error: null,
    chunk_count: 12,
    created_at: T,
    updated_at: T,
    ...overrides,
  }
}
