# Eval results: v2-phase4-gen-qwen2.5-7b

- Run: 2026-11-23T17:54:19+00:00 at commit `5dd0780`
- Generator: qwen2.5:7b-instruct · embedder: all-MiniLM-L6-v2 · judge: gemma-4-26b-a4b-it
- Chat retrieves top 5 chunks; retrieval metrics use `/search` top 10 with the standalone question

| group | n | errors | R@1 | R@3 | R@5 | R@10 | MRR | ctx recall | faithful | correct | refusal acc | false refusal | cite prec | cite chunk prec | grounded | search p50 s | search p95 s | chat p50 s | chat p95 s |
|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| overall | 90 | 0 | 0.867 | 0.953 | 0.967 | 0.967 | 0.951 | 0.953 | 0.983 | 0.940 | 1.000 | 0.013 | 0.968 | 0.847 | 0.851 | 1.88 | 2.54 | 12.32 | 24.00 |
| corpus:handbook | 30 | 0 | 0.940 | 1.000 | 1.000 | 1.000 | 1.000 | 1.000 | 1.000 | 0.900 | 1.000 | 0.040 | 0.975 | 0.942 | 0.833 | 1.79 | 2.09 | 8.96 | 14.58 |
| corpus:httpx | 30 | 0 | 0.900 | 0.980 | 1.000 | 1.000 | 0.980 | 0.960 | 1.000 | 0.960 | 1.000 | 0.000 | 0.929 | 0.905 | 0.840 | 1.98 | 2.70 | 13.94 | 27.39 |
| corpus:rfc9110 | 30 | 0 | 0.760 | 0.880 | 0.900 | 0.900 | 0.873 | 0.900 | 0.950 | 0.960 | 1.000 | 0.000 | 1.000 | 0.705 | 0.880 | 1.92 | 4.11 | 16.07 | 23.07 |
| type:multi_hop | 18 | 0 | 0.611 | 0.861 | 0.917 | 0.917 | 0.907 | 0.917 | 0.926 | 0.889 | – | 0.056 | 0.941 | 0.784 | 1.000 | 1.91 | 2.70 | 16.07 | 27.39 |
| type:multi_turn | 15 | 0 | 1.000 | 1.000 | 1.000 | 1.000 | 1.000 | 0.933 | 1.000 | 0.933 | – | 0.000 | 1.000 | 1.000 | 0.267 | 1.96 | 4.11 | 16.74 | 40.80 |
| type:single_hop | 42 | 0 | 0.929 | 0.976 | 0.976 | 0.976 | 0.952 | 0.976 | 1.000 | 0.964 | – | 0.000 | 0.976 | 0.857 | 1.000 | 1.88 | 2.46 | 12.32 | 19.67 |
| type:unanswerable | 15 | 0 | – | – | – | – | – | – | – | – | 1.000 | – | – | – | – | 1.78 | 2.36 | 10.10 | 13.73 |

## Caveats

- The judge is gemma-4-26b-a4b-it, a different model from the generator (qwen2.5:7b-instruct), which limits but does not remove self-preference bias. Faithfulness and correctness are judged; retrieval metrics, refusal flags aside, are computed from evidence quotes.
- Hand check not done: judge not hand-checked against human labels (`make eval-spotcheck`, then `make eval-agreement` to do so).
- Citation precision is document-level: a cited source counts if its document holds one of the item's evidence quotes. Runs before phase 4 list the source of every retrieved chunk instead of the cited sources, so they mostly measure retrieval; and a corpus of one document (RFC 9110) scores 1.0 by construction. Chunk citation precision (phase 4 runs) counts a cited chunk if its own text holds an evidence quote; grounded is the share of non-refused answers with at least one valid citation.
- Errored items (API failures or v1's apology answers) count only in `errors`.
