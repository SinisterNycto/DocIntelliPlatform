# Eval results: v1-retrieval

- Run: 2026-11-21T21:43:29+00:00 at commit `b1f4439`
- Retrieval only: no answers were generated or judged; embedder: all-MiniLM-L6-v2; metrics use `/search` top 10 with the standalone question
- Unanswerable questions are skipped: they have no evidence to retrieve.

| group | n | errors | R@1 | R@3 | R@5 | R@10 | MRR | search p50 s | search p95 s |
|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| overall | 75 | 0 | 0.540 | 0.860 | 0.907 | 0.953 | 0.732 | 1.26 | 1.42 |
| corpus:handbook | 25 | 0 | 0.680 | 0.960 | 1.000 | 1.000 | 0.841 | 1.25 | 1.42 |
| corpus:httpx | 25 | 0 | 0.480 | 0.860 | 0.940 | 0.980 | 0.710 | 1.27 | 1.49 |
| corpus:rfc9110 | 25 | 0 | 0.460 | 0.760 | 0.780 | 0.880 | 0.645 | 1.28 | 1.42 |
| type:multi_hop | 18 | 0 | 0.361 | 0.639 | 0.722 | 0.861 | 0.640 | 1.25 | 1.49 |
| type:multi_turn | 15 | 0 | 0.800 | 1.000 | 1.000 | 1.000 | 0.900 | 1.25 | 1.35 |
| type:single_hop | 42 | 0 | 0.524 | 0.905 | 0.952 | 0.976 | 0.712 | 1.27 | 1.42 |

## Caveats

- Retrieval metrics are computed from evidence quotes, so no model is involved.
