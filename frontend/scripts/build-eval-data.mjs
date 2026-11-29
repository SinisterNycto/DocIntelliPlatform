// Builds src/data/eval.json from the committed eval results, so the numbers the app
// shows are never typed by hand.
//   npm run eval-data              write the file
//   npm run eval-data -- --check   exit 1 if the committed file differs
import { existsSync, mkdirSync, readFileSync, writeFileSync } from 'node:fs'
import path from 'node:path'
import { parseArgs } from 'node:util'

const committed = path.join(import.meta.dirname, '../src/data/eval.json')

// --results and --out are for the tests.
const { values } = parseArgs({
  options: {
    check: { type: 'boolean' },
    results: { type: 'string', default: path.join(import.meta.dirname, '../../eval/results') },
    out: { type: 'string', default: committed },
  },
})

const read = (label, name) =>
  JSON.parse(readFileSync(path.join(values.results, label, name), 'utf8'))

function readRun(label) {
  const meta = read(label, 'meta.json')
  const summary = read(label, 'summary.json')
  const corpora = Object.entries(summary)
    .filter(([group]) => group.startsWith('corpus:'))
    .map(([group, scores]) => [group.slice('corpus:'.length), scores])
  return {
    label: meta.label,
    started_at: meta.started_at,
    generator_model: meta.generator_model,
    // A retrieval-only run has no judge.
    judge_model: meta.judge_model ?? null,
    items: meta.items,
    overall: summary.overall,
    corpora: Object.fromEntries(corpora),
  }
}

// The page sets these two side by side, so they must share the questions, the judge and the
// model that wrote the answers.
const [before, after] = ['v1', 'v2-phase4'].map((label) => read(label, 'meta.json'))
for (const field of ['dataset_sha256', 'judge_model', 'generator_model']) {
  if (before[field] !== after[field]) {
    console.error(`v1 and v2-phase4 differ in ${field}, so their scores do not compare.`)
    process.exit(1)
  }
}

const data = {
  v1: readRun('v1'),
  // Answers from the phase 4 run; retrieval checked again with the phase 5 code.
  current: { ...readRun('v2-phase4'), retrieval: readRun('v2-phase5-retrieval') },
  stream: readRun('v2-phase5-stream'),
}
const text = `${JSON.stringify(data, null, 2)}\n`

if (!values.check) {
  mkdirSync(path.dirname(values.out), { recursive: true })
  writeFileSync(values.out, text)
} else if (!existsSync(values.out) || readFileSync(values.out, 'utf8') !== text) {
  console.error(`${values.out} does not match eval/results. Run: npm run eval-data`)
  process.exitCode = 1
}
