// The eval measures as the public pages name and format them. The scores come from eval.json.
import data from './eval.json'

export const score = (value: number) => value.toFixed(3)
export const percent = (value: number) => `${(value * 100).toFixed(1)}%`

export type Scores = typeof data.v1.overall

export const MEASURES: {
  name: string
  short?: string
  help: string
  value: (s: Scores) => string
}[] = [
  {
    name: 'Recall@5',
    help: 'Share of the needed quotes found in the top 5 search results',
    value: (s) => score(s['recall@5']),
  },
  {
    name: 'MRR',
    help: 'How high the first useful search result ranks; 1 means always first',
    value: (s) => score(s.mrr),
  },
  {
    name: 'Correctness',
    help: 'Judged against a reference answer; a partial answer counts half',
    value: (s) => score(s.correctness),
  },
  {
    name: 'Faithfulness',
    help: 'Share of claims supported by the passages the model was given',
    value: (s) => score(s.faithfulness),
  },
  {
    name: 'Refusal accuracy',
    help: 'Share of unanswerable questions that were declined',
    value: (s) => score(s.refusal_accuracy),
  },
  {
    name: 'False refusals',
    help: 'Share of answerable questions that were declined; lower is better',
    value: (s) => percent(s.false_refusal_rate),
  },
  {
    name: 'Questions with no answer',
    short: 'No answer',
    help: 'Errors, left out of every other score',
    value: (s) => String(s.errors),
  },
]
