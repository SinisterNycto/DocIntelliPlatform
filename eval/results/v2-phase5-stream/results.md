# Eval results: v2-phase5-stream

- Run: 2026-11-28T07:39:01+00:00 at commit `c11c714`
- Generator: llama3.1:8b · embedder: all-MiniLM-L6-v2 · judge: gemma-4-26b-a4b-it
- Chat retrieves top 5 chunks; retrieval metrics use `/search` top 10 with the standalone question

| group | n | errors | R@1 | R@3 | R@5 | R@10 | MRR | ctx recall | faithful | correct | refusal acc | false refusal | cite prec | cite chunk prec | grounded | search p50 s | search p95 s | chat p50 s | chat p95 s | ttft p50 s | ttft p95 s |
|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| overall | 30 | 0 | 0.940 | 1.000 | 1.000 | 1.000 | 1.000 | 1.000 | 0.986 | 0.940 | 1.000 | 0.040 | 1.000 | 1.000 | 0.958 | 1.74 | 2.21 | 12.75 | 20.30 | 8.53 | 12.30 |
| corpus:handbook | 30 | 0 | 0.940 | 1.000 | 1.000 | 1.000 | 1.000 | 1.000 | 0.986 | 0.940 | 1.000 | 0.040 | 1.000 | 1.000 | 0.958 | 1.74 | 2.21 | 12.75 | 20.30 | 8.53 | 12.30 |
| type:multi_hop | 6 | 0 | 0.750 | 1.000 | 1.000 | 1.000 | 1.000 | 1.000 | 1.000 | 0.833 | – | 0.167 | 1.000 | 1.000 | 1.000 | 1.74 | 2.39 | 15.60 | 21.95 | 8.44 | 11.14 |
| type:multi_turn | 5 | 0 | 1.000 | 1.000 | 1.000 | 1.000 | 1.000 | 1.000 | 1.000 | 1.000 | – | 0.000 | 1.000 | 1.000 | 0.800 | 1.63 | 1.77 | 12.75 | 15.87 | 10.61 | 12.30 |
| type:single_hop | 14 | 0 | 1.000 | 1.000 | 1.000 | 1.000 | 1.000 | 1.000 | 0.976 | 0.964 | – | 0.000 | 1.000 | 1.000 | 1.000 | 1.75 | 2.21 | 12.59 | 20.30 | 9.47 | 17.87 |
| type:unanswerable | 5 | 0 | – | – | – | – | – | – | – | – | 1.000 | – | – | – | – | 1.74 | 1.91 | 9.89 | 13.67 | 8.25 | 12.17 |

## Caveats

- The judge is gemma-4-26b-a4b-it, a different model from the generator (llama3.1:8b), which limits but does not remove self-preference bias. Faithfulness and correctness are judged; retrieval metrics, refusal flags aside, are computed from evidence quotes.
- Hand check not done: judge not hand-checked against human labels (`make eval-spotcheck`, then `make eval-agreement` to do so).
- Citation precision is document-level: a cited source counts if its document holds one of the item's evidence quotes. Runs before phase 4 list the source of every retrieved chunk instead of the cited sources, so they mostly measure retrieval; and a corpus of one document (RFC 9110) scores 1.0 by construction. Chunk citation precision (phase 4 runs) counts a cited chunk if its own text holds an evidence quote; grounded is the share of non-refused answers with at least one valid citation.
- Errored items (API failures or v1's apology answers) count only in `errors`.
