# Eval results: v2-phase7-retrieval

- Run: 2026-12-02T08:46:45+00:00 at commit `a7c274b`
- Retrieval only: no answers were generated or judged; embedder: all-MiniLM-L6-v2; metrics use `/search` top 10 with the standalone question
- Unanswerable questions are skipped: they have no evidence to retrieve.

| group | n | errors | R@1 | R@3 | R@5 | R@10 | MRR | search p50 s | search p95 s |
|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| overall | 75 | 0 | 0.867 | 0.953 | 0.967 | 0.967 | 0.951 | 0.74 | 1.10 |
| corpus:handbook | 25 | 0 | 0.940 | 1.000 | 1.000 | 1.000 | 1.000 | 0.73 | 0.96 |
| corpus:httpx | 25 | 0 | 0.900 | 0.980 | 1.000 | 1.000 | 0.980 | 0.84 | 1.67 |
| corpus:rfc9110 | 25 | 0 | 0.760 | 0.880 | 0.900 | 0.900 | 0.873 | 0.71 | 0.84 |
| type:multi_hop | 18 | 0 | 0.611 | 0.861 | 0.917 | 0.917 | 0.907 | 0.74 | 1.10 |
| type:multi_turn | 15 | 0 | 1.000 | 1.000 | 1.000 | 1.000 | 1.000 | 0.70 | 1.15 |
| type:single_hop | 42 | 0 | 0.929 | 0.976 | 0.976 | 0.976 | 0.952 | 0.73 | 0.98 |

## Caveats

- Retrieval metrics are computed from evidence quotes, so no model is involved.
