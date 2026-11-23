# Eval results: v2-phase4

- Run: 2026-11-23T14:48:28+00:00 at commit `4a7cc57`
- Generator: gemma-4-26b-a4b-it · embedder: all-MiniLM-L6-v2 · judge: gemma-4-26b-a4b-it
- Chat retrieves top 5 chunks; retrieval metrics use `/search` top 10 with the standalone question

| group | n | errors | R@1 | R@3 | R@5 | R@10 | MRR | ctx recall | faithful | correct | refusal acc | false refusal | cite prec | cite chunk prec | grounded | search p50 s | search p95 s | chat p50 s | chat p95 s |
|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| overall | 90 | 5 | 0.857 | 0.950 | 0.964 | 0.964 | 0.948 | 0.921 | 0.986 | 0.957 | 1.000 | 0.014 | 0.973 | 0.857 | 0.986 | 1.12 | 7.07 | 6.81 | 15.98 |
| corpus:handbook | 30 | 2 | 0.935 | 1.000 | 1.000 | 1.000 | 1.000 | 1.000 | 1.000 | 0.978 | 1.000 | 0.000 | 1.000 | 0.964 | 1.000 | 0.87 | 5.75 | 10.24 | 20.41 |
| corpus:httpx | 30 | 1 | 0.896 | 0.979 | 1.000 | 1.000 | 0.979 | 0.958 | 1.000 | 1.000 | 1.000 | 0.000 | 0.924 | 0.847 | 1.000 | 1.27 | 7.07 | 5.84 | 14.96 |
| corpus:rfc9110 | 30 | 2 | 0.739 | 0.870 | 0.891 | 0.891 | 0.862 | 0.804 | 0.955 | 0.891 | 1.000 | 0.043 | 1.000 | 0.750 | 0.955 | 1.02 | 7.50 | 4.46 | 10.83 |
| type:multi_hop | 18 | 0 | 0.611 | 0.861 | 0.917 | 0.917 | 0.907 | 0.917 | 1.000 | 0.972 | – | 0.000 | 0.981 | 0.861 | 1.000 | 0.80 | 5.14 | 5.58 | 20.41 |
| type:multi_turn | 15 | 5 | 1.000 | 1.000 | 1.000 | 1.000 | 1.000 | 0.700 | 0.889 | 0.900 | – | 0.100 | 1.000 | 0.875 | 0.889 | 1.01 | 10.05 | 5.84 | 15.98 |
| type:single_hop | 42 | 0 | 0.929 | 0.976 | 0.976 | 0.976 | 0.952 | 0.976 | 1.000 | 0.964 | – | 0.000 | 0.964 | 0.851 | 1.000 | 1.17 | 7.07 | 6.81 | 13.65 |
| type:unanswerable | 15 | 0 | – | – | – | – | – | – | – | – | 1.000 | – | – | – | – | 0.91 | 7.50 | 7.49 | 51.87 |

## Caveats

- The judge is gemma-4-26b-a4b-it, the same model that writes v1's answers, so it may favour its own answers (self-preference bias). Faithfulness and correctness are judged; retrieval metrics, refusal flags aside, are computed from evidence quotes.
- Hand check not done: judge not hand-checked against human labels (`make eval-spotcheck`, then `make eval-agreement` to do so).
- Citation precision is document-level: a cited source counts if its document holds one of the item's evidence quotes. Runs before phase 4 list the source of every retrieved chunk instead of the cited sources, so they mostly measure retrieval; and a corpus of one document (RFC 9110) scores 1.0 by construction. Chunk citation precision (phase 4 runs) counts a cited chunk if its own text holds an evidence quote; grounded is the share of non-refused answers with at least one valid citation.
- Errored items (API failures or v1's apology answers) count only in `errors`.
