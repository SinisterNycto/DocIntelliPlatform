# DocIntelli eval suite

A black-box harness that measures retrieval and answer quality over HTTP, exactly as a client sees the API. It exists so every retrieval change in v2 comes with before/after numbers (`docs/architecture.md`, principle 3). Results are committed in `results/<label>/`.

## What is measured

The 90 questions in `datasets/questions.jsonl` cover three corpora (`corpora/README.md`): 30 per corpus, made up of 14 single-hop, 6 multi-hop, 5 unanswerable and 5 multi-turn questions.

Each question is labelled with **evidence quotes**: verbatim sentences from the source that hold the answer. Quotes are matched against text rather than chunk IDs (D13), so labels survive any change to chunking, embedders or indexes. A retrieved chunk "holds" a quote if the normalized quote is a substring of it, or if the chunk holds a prefix or suffix of the quote covering at least 60 % of it and at least 24 characters (the case where a chunk boundary splits the quote).

| Metric | Computed from | Over |
|---|---|---|
| recall@1/3/5/10 | share of an item's evidence quotes found in the top-k `/search` results for the standalone question | answerable items |
| MRR | 1 / rank of the first search result holding any evidence quote | answerable items |
| context recall | share of evidence quotes found in the chunks actually put in the chat prompt (`contexts`) | answerable items |
| faithfulness | judge splits the answer into claims; share supported by the prompt contexts | non-refused answers with at least one claim |
| correctness | judge label against the reference answer: correct 1, partial 0.5, incorrect 0 | answerable items |
| refusal accuracy | share of unanswerable items the system declined | unanswerable items |
| false refusal rate | share of answerable items the system declined | answerable items |
| citation precision | share of cited sources whose document holds an evidence quote (document level) | answerable, non-refused items |
| search / chat p50, p95 | wall-clock seconds measured by the client (final chat turn) | all non-errored items |

Multi-turn questions are asked turn by turn, with the chat history reset before each conversation. Only the final turn is scored. Its labelled `standalone` rewrite is what `/search` receives.

Items where the API failed after retries, or v1 returned its apology text ("I'm sorry, …"), are counted in `errors` and left out of every quality metric.

### The judge
Faithfulness, correctness and the refusal flag come from Gemini 2.5 Flash (temperature 0, structured JSON output). That is the same model v1 uses to answer, so the judge may favour its own answers. Every report says so, next to a hand check: `make eval-spotcheck` samples 20 judged items (at least 3 unanswerable and 3 multi-turn), a human fills in their own label, and `make eval-agreement` reports label agreement, refusal agreement and Cohen's κ in `results.md`.

## Running it

One-time setup:
1. Add `EVAL_AUTH_TOKEN` to `backend/.env`: at least 32 random characters, e.g. from `python3 -c "import secrets; print(secrets.token_urlsafe(32))"`. The API accepts it only with `ENV=development` and refuses to start in production if it is set.
2. Nothing else: the eval stack writes vectors to its own Pinecone index, `docintelli-eval-<embedder>` (e.g. `docintelli-eval-minilm-l6`), which the API creates on first ingest, so eval data never touches the dev or demo index.

Each run:
```bash
make eval-up              # api on :8001 + worker, using the eval index and token
make eval LABEL=v1        # fetch → setup → run → judge → report
make eval-spotcheck LABEL=v1   # then fill in human_label / human_refusal in results/v1/spotcheck.csv
make eval-agreement LABEL=v1
make eval-down
```

The stages can also be run one at a time (`eval-fetch`, `eval-setup`, `eval-run`, `eval-judge`, `eval-report`):
- `setup` creates one project per corpus (`eval-<corpus>`), ingests every document, waits until all are `completed`, then waits until search returns results. Project ids go in `eval/.state.json`, so later runs reuse them. A failed document stops setup with its name and error. `make eval-teardown` deletes the projects.
- `run` overwrites `results/<label>/raw.jsonl` and `meta.json` (git sha, dataset hash). Add `ARGS="--limit 3"` or `ARGS="--corpus handbook"` for a quick check. With `--resume` it keeps the records that finished without error and asks only the rest, so a run can be spread over several sessions (`ARGS="--corpus httpx --resume"`, then the next corpus) or continued after a crash.
- `run --retrieval-only` (`make eval-run LABEL=v1-retrieval ARGS="--retrieval-only"`, then `make eval-report LABEL=v1-retrieval`) only calls `/search`: no chat, no LLM, no quota, unanswerable questions skipped. It yields recall@k, MRR and search latency, and no judge step is needed. Multi-turn questions use their labelled standalone rewrite, so their retrieval numbers are an upper bound on what v1 gets after its own question rewriting.
- `judge` writes `judged.jsonl` and resumes where it stopped if interrupted.
- `report` writes `summary.json` and `results.md`.

## The offline lab (phase 4)
`lab/` screens retrieval configurations without Pinecone, MongoDB or an LLM: it runs the app's own chunker, embedder adapters, fusion and reranker over the three corpora in memory (extraction results are cached in `.cache/extracted/`, embeddings in `.cache/embeddings.sqlite`), so one configuration costs about a minute instead of a re-ingest. `make lab SWEEP=<name>` runs a sweep from `lab/sweeps.py` and writes `results/lab/<name>.json`; `python -m lab table <name>` renders it. The lab is **screening only**: it was calibrated against `v2-phase3-retrieval` (the `baseline` sweep must reproduce its recall and MRR), and the winners are confirmed by a black-box stack run, which is what the committed results rest on. Delete `.cache/extracted/` after changing an extractor.

## Models, cost and rate limits
- **Which models.** v1 answers with `LLM_MODEL` (default `gemini-2.5-flash`). A free Gemini key allows only 20 requests a day for that model, far short of one run, so `make eval-up` points the eval stack at Gemma 4 (`GEN_MODEL`, default `gemma-4-26b-a4b-it`: 30 requests/min, 16K tokens/min, 14.4K requests/day on the free tier) and the judge uses `JUDGE_MODEL` (same default). Both names are recorded in `meta.json` and printed in `results.md`; override them on the command line, e.g. `make eval-up eval GEN_MODEL=gemini-2.5-flash` on a key with real quota. `run --resume` refuses to continue a label that another model answered.
- **Volume.** A full run makes about 75 searches and 105 chat turns, then up to 180 judge calls. Each v1 chat turn costs two LLM calls: v1 saves the user's message before loading history, so even a first question goes through the condensation call (and appears twice in the answer prompt). That is v1 behaviour being measured, not a harness choice.
- **Pacing.** Tokens per minute is the tight limit, so chat turns are paced to `EVAL_CHAT_RPM` (default 5) and the judge to `EVAL_JUDGE_RPM` (default 10). If v1 still hits a provider limit it answers with its error text, which the harness counts in `errors`; `run --resume` re-asks just those.
- **Slow ingestion.** The 194-page RFC takes about 6 minutes to parse with CPU-only docling in Docker, and its 693 vectors can take far longer to upload on a slow link. The eval stack therefore allows each ingestion task an hour (`INGEST_TIME_LIMIT_S=3600` in `docker-compose.eval.yml`), and `setup` waits up to `EVAL_SETUP_TIMEOUT_S` (default 3900 s).
- The API's own limits (chat 20/min, ingestion 10/min, search 60/min) are waited out using `Retry-After`, and the judge backs off on 429/503. Expect roughly 40-60 minutes for a full run.

## Results so far
Same 90 questions, same Gemma 4 answering and judging, so the numbers compare directly. Raw rows and reports are in `results/<label>/`.

| Metric | v1 baseline (`v1`) | v2 phase 3 (`v2-phase3`) | Phase 3 threshold |
|---|---|---|---|
| Recall@5 | 0.907 | **0.919** | ≥ 0.887 |
| MRR | 0.732 | **0.765** | ≥ 0.712 |
| Correctness | 0.827 | **0.872** | ≥ 0.777 |
| Faithfulness | 0.970 | **0.988** | ≥ 0.92 |
| Refusal accuracy | 1.000 | **1.000** | ≥ 0.93 |
| False refusals | 14.7% | **9.5%** | ≤ 20% |
| RFC 9110 recall@5 / correctness / false refusals | 0.78 / 0.60 / 36% | 0.82 / 0.71 / 21% | no corpus loses more than 0.05 recall@5 |
| Search latency p50 / p95 | 1.3 s / 1.8 s | 0.6 s / 2.5 s | n/a |

Retrieval alone (`v2-phase3-retrieval`, no LLM) gives the same recall; it was run first and is the cleaner comparison with `v1-retrieval`. A Pinecone privacy check over all 871 vectors found nothing but IDs and `document_id`, `version`, `ordinal` (`make privacy-check`).

Read these with care:
- **One question has no answer.** `rfc9110-multi_turn-01` hit the Gemini API's `503 UNAVAILABLE` ("high demand") on every one of about 15 attempts, so it is counted in `errors` and excluded from the answer metrics. The 89 others were answered over several `--resume` passes.
- **The judge is the generator** (Gemma 4 grades Gemma 4) and its labels were not hand-checked, as in the v1 baseline.
- Phase 3 deliberately kept v1's chunking sizes, prompts and ranking, and changed the ingestion path (docling for PDFs, trafilatura for pages, an in-house fetcher), the vector store adapter and the embedding setup. What caused the gains was not isolated, and a single run on 90 questions with an LLM judge has noise of a few points, so read them as "no regression" rather than "better". Multi-turn ranking dipped slightly in the retrieval-only runs (MRR 0.90 to 0.84): a phase 4 target.

## Tests
`cd eval && ../backend/.venv/bin/pytest -q` checks the harness against a fake API, and checks that every evidence quote appears verbatim in its corpus snapshot, that every unanswerable question's key terms are absent from its corpus, and that the handbook PDFs match their Markdown sources. CI runs these on every push.
