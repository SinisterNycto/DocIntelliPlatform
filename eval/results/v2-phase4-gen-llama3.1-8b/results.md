# Eval results: v2-phase4-gen-llama3.1-8b

- Run: 2026-11-23T17:28:24+00:00 at commit `da56a02`
- Generator: llama3.1:8b · embedder: all-MiniLM-L6-v2 · judge: gemma-4-26b-a4b-it
- Chat retrieves top 5 chunks; retrieval metrics use `/search` top 10 with the standalone question

| group | n | errors | R@1 | R@3 | R@5 | R@10 | MRR | ctx recall | faithful | correct | refusal acc | false refusal | cite prec | cite chunk prec | grounded | search p50 s | search p95 s | chat p50 s | chat p95 s |
|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| overall | 90 | 0 | 0.867 | 0.953 | 0.967 | 0.967 | 0.951 | 0.953 | 0.939 | 0.867 | 1.000 | 0.040 | 0.947 | 0.833 | 0.958 | 1.89 | 2.48 | 11.32 | 20.03 |
| corpus:handbook | 30 | 0 | 0.940 | 1.000 | 1.000 | 1.000 | 1.000 | 1.000 | 0.978 | 0.960 | 1.000 | 0.040 | 0.957 | 0.957 | 0.958 | 1.90 | 2.37 | 9.75 | 14.39 |
| corpus:httpx | 30 | 0 | 0.900 | 0.980 | 1.000 | 1.000 | 0.980 | 0.960 | 0.870 | 0.760 | 1.000 | 0.000 | 0.893 | 0.760 | 1.000 | 1.92 | 2.77 | 10.30 | 16.88 |
| corpus:rfc9110 | 30 | 0 | 0.760 | 0.880 | 0.900 | 0.900 | 0.873 | 0.900 | 0.967 | 0.880 | 1.000 | 0.080 | 1.000 | 0.786 | 0.913 | 1.83 | 2.17 | 15.27 | 21.82 |
| type:multi_hop | 18 | 0 | 0.611 | 0.861 | 0.917 | 0.917 | 0.907 | 0.917 | 0.941 | 0.833 | – | 0.111 | 0.969 | 0.844 | 1.000 | 1.87 | 2.77 | 13.98 | 22.39 |
| type:multi_turn | 15 | 0 | 1.000 | 1.000 | 1.000 | 1.000 | 1.000 | 0.933 | 0.967 | 0.933 | – | 0.000 | 0.944 | 0.833 | 0.800 | 1.92 | 2.13 | 15.27 | 19.51 |
| type:single_hop | 42 | 0 | 0.929 | 0.976 | 0.976 | 0.976 | 0.952 | 0.976 | 0.927 | 0.857 | – | 0.024 | 0.939 | 0.829 | 1.000 | 1.94 | 2.57 | 10.52 | 16.36 |
| type:unanswerable | 15 | 0 | – | – | – | – | – | – | – | – | 1.000 | – | – | – | – | 1.77 | 2.29 | 9.92 | 15.74 |

## Caveats

- The judge is gemma-4-26b-a4b-it, a different model from the generator (llama3.1:8b), which limits but does not remove self-preference bias. Faithfulness and correctness are judged; retrieval metrics, refusal flags aside, are computed from evidence quotes.
- Hand check not done: judge not hand-checked against human labels (`make eval-spotcheck`, then `make eval-agreement` to do so).
- Citation precision is document-level: a cited source counts if its document holds one of the item's evidence quotes. Runs before phase 4 list the source of every retrieved chunk instead of the cited sources, so they mostly measure retrieval; and a corpus of one document (RFC 9110) scores 1.0 by construction. Chunk citation precision (phase 4 runs) counts a cited chunk if its own text holds an evidence quote; grounded is the share of non-refused answers with at least one valid citation.
- Errored items (API failures or v1's apology answers) count only in `errors`.
