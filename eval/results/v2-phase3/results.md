# Eval results: v2-phase3

- Run: 2026-11-22T16:33:33+00:00 at commit `dadef8a`
- Generator: gemma-4-26b-a4b-it · embedder: all-MiniLM-L6-v2 · judge: gemma-4-26b-a4b-it
- Chat retrieves top 5 chunks; retrieval metrics use `/search` top 10 with the standalone question

| group | n | errors | R@1 | R@3 | R@5 | R@10 | MRR | ctx recall | faithful | correct | refusal acc | false refusal | cite prec | search p50 s | search p95 s | chat p50 s | chat p95 s |
|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| overall | 90 | 1 | 0.608 | 0.831 | 0.919 | 0.939 | 0.765 | 0.851 | 0.988 | 0.872 | 1.000 | 0.095 | 0.566 | 0.60 | 2.45 | 9.72 | 21.76 |
| corpus:handbook | 30 | 0 | 0.760 | 0.940 | 1.000 | 1.000 | 0.883 | 0.960 | 1.000 | 0.960 | 1.000 | 0.040 | 0.345 | 0.61 | 2.45 | 9.41 | 19.99 |
| corpus:httpx | 30 | 0 | 0.480 | 0.800 | 0.940 | 0.980 | 0.680 | 0.900 | 0.965 | 0.940 | 1.000 | 0.040 | 0.462 | 0.61 | 1.51 | 9.34 | 19.09 |
| corpus:rfc9110 | 30 | 1 | 0.583 | 0.750 | 0.812 | 0.833 | 0.729 | 0.688 | 1.000 | 0.708 | 1.000 | 0.208 | 1.000 | 0.55 | 7.23 | 10.03 | 31.30 |
| type:multi_hop | 18 | 0 | 0.389 | 0.639 | 0.778 | 0.861 | 0.693 | 0.778 | 0.980 | 0.861 | – | 0.056 | 0.588 | 0.57 | 2.71 | 10.69 | 31.30 |
| type:multi_turn | 15 | 1 | 0.786 | 0.929 | 1.000 | 1.000 | 0.863 | 0.643 | 0.944 | 0.643 | – | 0.357 | 0.515 | 0.62 | 2.44 | 10.61 | 19.05 |
| type:single_hop | 42 | 0 | 0.643 | 0.881 | 0.952 | 0.952 | 0.763 | 0.952 | 1.000 | 0.952 | – | 0.024 | 0.568 | 0.61 | 7.22 | 9.72 | 24.58 |
| type:unanswerable | 15 | 0 | – | – | – | – | – | – | – | – | 1.000 | – | – | 0.58 | 1.53 | 8.84 | 18.01 |

## Caveats

- The judge is gemma-4-26b-a4b-it, the same model that writes v1's answers, so it may favour its own answers (self-preference bias). Faithfulness and correctness are judged; retrieval metrics, refusal flags aside, are computed from evidence quotes.
- Hand check not done: judge not hand-checked against human labels (`make eval-spotcheck`, then `make eval-agreement` to do so).
- Citation precision is document-level: a cited source counts if its document holds one of the item's evidence quotes. v1 lists the source of every retrieved chunk, not only those the answer used, so this mostly measures retrieval; and a corpus of one document (RFC 9110) scores 1.0 by construction.
- Errored items (API failures or v1's apology answers) count only in `errors`.
