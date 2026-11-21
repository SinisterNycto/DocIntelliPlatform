# Eval results: v1

- Run: 2026-11-21T21:57:09+00:00 at commit `523a3d4`
- Generator: gemma-4-26b-a4b-it · embedder: all-MiniLM-L6-v2 · judge: gemma-4-26b-a4b-it
- Chat retrieves top 5 chunks; retrieval metrics use `/search` top 10 with the standalone question

| group | n | errors | R@1 | R@3 | R@5 | R@10 | MRR | ctx recall | faithful | correct | refusal acc | false refusal | cite prec | search p50 s | search p95 s | chat p50 s | chat p95 s |
|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| overall | 90 | 0 | 0.540 | 0.860 | 0.907 | 0.953 | 0.732 | 0.840 | 0.970 | 0.827 | 1.000 | 0.147 | 0.545 | 1.31 | 1.79 | 10.01 | 18.67 |
| corpus:handbook | 30 | 0 | 0.680 | 0.960 | 1.000 | 1.000 | 0.841 | 0.960 | 0.986 | 0.940 | 1.000 | 0.040 | 0.378 | 1.42 | 1.80 | 9.53 | 18.67 |
| corpus:httpx | 30 | 0 | 0.480 | 0.860 | 0.940 | 0.980 | 0.710 | 0.900 | 0.976 | 0.940 | 1.000 | 0.040 | 0.448 | 1.30 | 2.03 | 11.12 | 20.74 |
| corpus:rfc9110 | 30 | 0 | 0.460 | 0.760 | 0.780 | 0.880 | 0.645 | 0.660 | 0.935 | 0.600 | 1.000 | 0.360 | 1.000 | 1.29 | 1.58 | 9.58 | 12.48 |
| type:multi_hop | 18 | 0 | 0.361 | 0.639 | 0.722 | 0.861 | 0.640 | 0.722 | 0.906 | 0.750 | – | 0.167 | 0.476 | 1.27 | 1.79 | 10.33 | 20.22 |
| type:multi_turn | 15 | 0 | 0.800 | 1.000 | 1.000 | 1.000 | 0.900 | 0.667 | 1.000 | 0.667 | – | 0.333 | 0.573 | 1.42 | 2.32 | 9.37 | 18.67 |
| type:single_hop | 42 | 0 | 0.524 | 0.905 | 0.952 | 0.976 | 0.712 | 0.952 | 0.986 | 0.917 | – | 0.071 | 0.564 | 1.30 | 1.52 | 10.42 | 15.49 |
| type:unanswerable | 15 | 0 | – | – | – | – | – | – | – | – | 1.000 | – | – | 1.29 | 1.95 | 8.42 | 19.50 |

## Caveats

- The judge is gemma-4-26b-a4b-it, the same model that writes v1's answers, so it may favour its own answers (self-preference bias). Faithfulness and correctness are judged; retrieval metrics, refusal flags aside, are computed from evidence quotes.
- Hand check not done: judge not hand-checked against human labels (`make eval-spotcheck`, then `make eval-agreement` to do so).
- Citation precision is document-level: a cited source counts if its document holds one of the item's evidence quotes. v1 lists the source of every retrieved chunk, not only those the answer used, so this mostly measures retrieval; and a corpus of one document (RFC 9110) scores 1.0 by construction.
- Errored items (API failures or v1's apology answers) count only in `errors`.
