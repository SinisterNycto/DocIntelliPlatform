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
2. `make eval-index` creates the `docintelli-eval` Pinecone index (384 dims, cosine), so eval data never touches the demo index.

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

## Cost and rate limits
- A full run makes about 90 searches and 105 chat turns, then up to 180 judge calls. Each v1 chat turn costs two Gemini 2.5 Flash calls: v1 saves the user's message before loading history, so even a first question goes through the condensation call (and appears twice in the answer prompt). That is v1 behaviour being measured, not a harness choice.
- On a free-tier Gemini key, v1's own calls can hit Gemini's rate limit; v1 then answers with its error text, which the harness counts in `errors`. If the smoke run shows many, lower the pace or use a paid key.
- The API's own limits (chat 20/min, ingestion 10/min, search 60/min) are waited out using `Retry-After`. The judge is throttled to `EVAL_JUDGE_RPM` (default 10) and backs off on 429/503. Expect 30–60 minutes for a full run.

## Tests
`cd eval && ../backend/.venv/bin/pytest -q` checks the harness against a fake API, and checks that every evidence quote appears verbatim in its corpus snapshot, that every unanswerable question's key terms are absent from its corpus, and that the handbook PDFs match their Markdown sources. CI runs these on every push.
