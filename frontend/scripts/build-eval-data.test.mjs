// The committed src/data/eval.json must be what the script makes from eval/results.
import { spawnSync } from 'node:child_process'
import { cpSync, existsSync, mkdtempSync, readFileSync, rmSync, writeFileSync } from 'node:fs'
import { tmpdir } from 'node:os'
import path from 'node:path'
import { describe, expect, it } from 'vitest'

const here = import.meta.dirname
const script = path.join(here, 'build-eval-data.mjs')
const committed = path.join(here, '../src/data/eval.json')
const results = path.join(here, '../../eval/results')

const read = (file) => JSON.parse(readFileSync(file, 'utf8'))
const summary = (label) => read(path.join(results, label, 'summary.json'))
const run = (...args) => spawnSync(process.execPath, [script, ...args], { encoding: 'utf8' })

describe('eval data', () => {
  it('copies each run from its summary and meta files', () => {
    const data = read(committed)
    const runs = [
      [data.v1, 'v1'],
      [data.current, 'v2-phase4'],
      [data.current.retrieval, 'v2-phase5-retrieval'],
      [data.stream, 'v2-phase5-stream'],
    ]
    for (const [entry, label] of runs) {
      const meta = read(path.join(results, label, 'meta.json'))
      expect(entry.label).toBe(label)
      expect(entry.started_at).toBe(meta.started_at)
      expect(entry.generator_model).toBe(meta.generator_model)
      expect(entry.judge_model).toBe(meta.judge_model ?? null)
      expect(entry.items).toBe(meta.items)
      expect(entry.overall).toEqual(summary(label).overall)
      for (const [corpus, scores] of Object.entries(entry.corpora)) {
        expect(scores).toEqual(summary(label)[`corpus:${corpus}`])
      }
    }
    expect(data.current.overall['recall@5']).toBe(summary('v2-phase4').overall['recall@5'])
    expect(Object.keys(data.current.corpora)).toEqual(['handbook', 'httpx', 'rfc9110'])
    expect(Object.keys(data.stream.corpora)).toEqual(['handbook'])
  })

  it('passes --check on the committed file', () => {
    const result = run('--check')
    expect(result.stderr).toBe('')
    expect(result.status).toBe(0)
  })

  it.each(['dataset_sha256', 'judge_model', 'generator_model'])(
    'refuses to compare v1 and current when their %s differs',
    (field) => {
      const dir = mkdtempSync(path.join(tmpdir(), 'eval-data-'))
      const copy = path.join(dir, 'results')
      const out = path.join(dir, 'eval.json')
      try {
        for (const label of ['v1', 'v2-phase4', 'v2-phase5-retrieval', 'v2-phase5-stream']) {
          for (const name of ['meta.json', 'summary.json']) {
            cpSync(path.join(results, label, name), path.join(copy, label, name))
          }
        }
        expect(run('--results', copy, '--out', out).status).toBe(0)
        rmSync(out)

        const file = path.join(copy, 'v2-phase4', 'meta.json')
        writeFileSync(file, JSON.stringify({ ...read(file), [field]: 'something-else' }))
        for (const mode of [[], ['--check']]) {
          const result = run(...mode, '--results', copy, '--out', out)
          expect(result.status).toBe(1)
          expect(result.stderr).toContain(`v1 and v2-phase4 differ in ${field}`)
        }
        expect(existsSync(out)).toBe(false)
      } finally {
        rmSync(dir, { recursive: true, force: true })
      }
    },
  )

  it('fails --check when the file differs or is missing, and leaves it alone', () => {
    const dir = mkdtempSync(path.join(tmpdir(), 'eval-data-'))
    const out = path.join(dir, 'eval.json')
    try {
      expect(run('--check', '--out', out).status).toBe(1)

      expect(run('--out', out).status).toBe(0)
      expect(readFileSync(out, 'utf8')).toBe(readFileSync(committed, 'utf8'))
      expect(run('--check', '--out', out).status).toBe(0)

      const stale = readFileSync(out, 'utf8').replace('"errors": 5', '"errors": 0')
      writeFileSync(out, stale)
      const result = run('--check', '--out', out)
      expect(result.status).toBe(1)
      expect(result.stderr).toContain('npm run eval-data')
      expect(readFileSync(out, 'utf8')).toBe(stale)
    } finally {
      rmSync(dir, { recursive: true, force: true })
    }
  })
})
