# Eval results: v2-phase3-retrieval

- Run: 2026-11-22T16:32:08+00:00 at commit `938fa58`
- Retrieval only: no answers were generated or judged; embedder: all-MiniLM-L6-v2; metrics use `/search` top 10 with the standalone question
- Unanswerable questions are skipped: they have no evidence to retrieve.

| group | n | errors | R@1 | R@3 | R@5 | R@10 | MRR | search p50 s | search p95 s |
|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| overall | 75 | 0 | 0.600 | 0.833 | 0.920 | 0.940 | 0.761 | 0.50 | 0.65 |
| corpus:handbook | 25 | 0 | 0.760 | 0.940 | 1.000 | 1.000 | 0.883 | 0.48 | 0.62 |
| corpus:httpx | 25 | 0 | 0.480 | 0.800 | 0.940 | 0.980 | 0.680 | 0.54 | 0.69 |
| corpus:rfc9110 | 25 | 0 | 0.560 | 0.760 | 0.820 | 0.840 | 0.720 | 0.51 | 0.65 |
| type:multi_hop | 18 | 0 | 0.389 | 0.639 | 0.778 | 0.861 | 0.693 | 0.47 | 0.69 |
| type:multi_turn | 15 | 0 | 0.733 | 0.933 | 1.000 | 1.000 | 0.839 | 0.48 | 0.63 |
| type:single_hop | 42 | 0 | 0.643 | 0.881 | 0.952 | 0.952 | 0.763 | 0.53 | 0.65 |

## Caveats

- Retrieval metrics are computed from evidence quotes, so no model is involved.
