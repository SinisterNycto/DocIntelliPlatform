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
| search / chat / ttft p50, p95 | wall-clock seconds measured by the client: `/search`, the whole final chat turn, and the time from the request to the first streamed token (`ttft`; empty for retrieval-only runs and for raw files recorded before the stream existed) | all non-errored items |

Chat goes through the thread API, the way a client does: each item gets its own thread (`POST /api/projects/{id}/threads`), its turns are sent in order with `POST /api/threads/{id}/messages` (a `text/event-stream` answer: `retrieval`, `token`*, `citations`, `done`, or a terminal `error`), and the thread is deleted afterwards, even when the item failed. The harness reads the whole stream: the final answer is the `citations` event's `content`, `contexts` are the `retrieval` event's passages, and the time to the first `token` is recorded as `ttft_s`. A thread starts empty, so multi-turn questions need no history reset. The harness's retry policy (429 waited out with `Retry-After`, three backed-off retries on 5xx or network errors) applies to the response before the stream starts; a stream that breaks half way is an error for that item, because asking again would add a second question to the thread. Only the final turn is scored. Its labelled `standalone` rewrite is what `/search` receives.

Items where the API failed after retries, the stream ended with an `error` event, or ended without a `done` or `error` event (recorded as `llm error: stream_incomplete: ...`; a malformed event is an `api error 0`), recorded as `llm error: <code>: <message>`, or a v1 run returned its apology text ("I'm sorry, …"), are counted in `errors` and left out of every quality metric.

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

## From feedback to eval items
A thumbs-down answer is a good source of new questions, but only through a human (D29): the export quotes users' questions and answers from their documents, and an eval item needs evidence quotes only a person can choose.

```bash
make feedback-export PROJECT=<project id>                              # dev stack
make feedback-export PROJECT=<project id> CORPUS=handbook STACK=eval   # eval stack
make feedback-export PROJECT=<project id> ARGS="--since 2026-11-01"    # rated from that UTC date
```

The stack must be running. The tool (`python -m app.tools.export_feedback`, run inside the API container) only writes to stdout; the target redirects it to `eval/candidates/<project id>-<date>.jsonl`. That folder is gitignored. Running it again the same day replaces the file, so copy it before editing. A failed or empty export writes nothing: it keeps the earlier file and leaves a `.part` file there. `PROJECT` must be the 24-character project id and `STACK` is `dev` or `eval`.

Each line is one rated-down answer: `turns` (the thread's questions up to it), `standalone` (the question retrieval searched for; the last question once the trace has expired, after 30 days by default), empty `answer` and `evidence`, and a `draft` object with the bad answer, the user's comment, the cited sources and when it was rated. A draft is **not** a valid item, so the loader refuses it. To turn one into an item:

1. Decide whether it may be published at all. `datasets/` is committed to a public repo: nothing from a private document goes in, not the question, the answer or a quote. Only questions about a corpus in `corpora/manifest.json` qualify.
2. Write the correct `answer` and the `evidence` (`doc` key and a verbatim quote of 6 to 40 words from that document's snapshot). If the documents don't answer it, set `type` to `unanswerable`, keep `answer` null and `evidence` empty, and add `absent_terms`.
3. Check `type`, `turns` and `standalone`: drop turns the question doesn't depend on (a retried question shows up twice). A single-turn item has one turn equal to `standalone`; `multi_hop` needs at least two quotes.
4. Set `corpus`, give it an id like `<corpus>-<type>-NN`, delete `draft`, and move the line into `datasets/questions.jsonl`.
5. Update the expected counts in `tests/test_questions.py` and run the eval tests. A changed question set has a new dataset hash, so its numbers don't compare directly with earlier runs.

## The offline lab (phase 4)
`lab/` screens retrieval configurations without Pinecone, MongoDB or an LLM: it runs the app's own chunker, embedder adapters, fusion and reranker over the three corpora in memory (extraction results are cached in `.cache/extracted/`, embeddings in `.cache/embeddings.sqlite`), so one configuration costs about a minute instead of a re-ingest. `make lab SWEEP=<name>` runs a sweep from `lab/sweeps.py` and writes `results/lab/<name>.json`; `python -m lab table <name>` renders it. The lab is **screening only**: it was calibrated against `v2-phase3-retrieval` (the `baseline` sweep must reproduce its recall and MRR), and the winners are confirmed by a black-box stack run, which is what the committed results rest on. Delete `.cache/extracted/` after changing an extractor.

## Models, cost and rate limits
- **Which models.** v1 answers with `LLM_MODEL` (default `gemini-2.5-flash`). A free Gemini key allows only 20 requests a day for that model, far short of one run, so `make eval-up` points the eval stack at Gemma 4 (`GEN_MODEL`, default `gemma-4-26b-a4b-it`: 30 requests/min, 16K tokens/min, 14.4K requests/day on the free tier) and the judge uses `JUDGE_MODEL` (same default). Both names are recorded in `meta.json` and printed in `results.md`; override them on the command line, e.g. `make eval-up eval GEN_MODEL=gemini-2.5-flash` on a key with real quota. `run --resume` refuses to continue a label that another model answered.
- **Volume.** A full run makes about 75 searches and 105 chat turns, then up to 180 judge calls. Each v1 chat turn costs two LLM calls: v1 saves the user's message before loading history, so even a first question goes through the condensation call (and appears twice in the answer prompt). That is v1 behaviour being measured, not a harness choice.
- **Pacing.** Tokens per minute is the tight limit, so chat turns are paced to `EVAL_CHAT_RPM` (default 5) and the judge to `EVAL_JUDGE_RPM` (default 10). If the provider still limits a call, the stream ends with an `error` event (v1 answered with its error text instead); the harness counts either in `errors`, and `run --resume` re-asks just those.
- **Slow ingestion.** The 194-page RFC takes about 6 minutes to parse with CPU-only docling in Docker, and its 693 vectors can take far longer to upload on a slow link. The eval stack therefore allows each ingestion task an hour (`INGEST_TIME_LIMIT_S=3600` in `docker-compose.eval.yml`), and `setup` waits up to `EVAL_SETUP_TIMEOUT_S` (default 3900 s).
- The API's own limits (chat 20/min on the message stream, ingestion 10/min, search 60/min) are waited out using `Retry-After`, and the judge backs off on 429/503. Expect roughly 40-60 minutes for a full run.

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

## Phase 4 results: retrieval quality, step by step

Every step was screened in the offline lab (`lab/`, `make lab SWEEP=<name>`): the app's own chunker, embedders, fusion and reranker over the three corpora in memory, 75 answerable questions, `/search`-style top 10. The lab was calibrated first: its baseline sweep reproduced the phase 3 stack run (R@5 0.907 vs 0.920, MRR 0.766 vs 0.761), and at the end the **stack run of the final configuration (`v2-phase4-retrieval`) matched the lab's final row exactly** (R@5 0.967, MRR 0.951). The raw rows are in `results/lab/*.json`.

**Keep rule, fixed before the numbers were seen:** a step's change becomes the default only if its target metric (recall@5; MRR breaks ties) improves by at least 0.02 on the 75 questions, no corpus loses more than 0.05 recall@5, and its cost fits (reranking at most +300 ms p95 on CPU). One question is worth 0.013 recall, so a smaller change is noise. A step that fails is listed as "not kept" and the default stays.

| step | variant | R@5 | MRR | context recall | handbook / httpx / rfc9110 R@5 | verdict | cost or note |
|---|---|---:|---:|---:|---|---|---|
| 1 Chunking | legacy: 1000 characters, 200 overlap, per page (phase 3) | 0.907 | 0.766 | – | 0.96 / 0.94 / 0.82 | baseline |  |
|  | structured 256 tokens, no overlap, headings not embedded | 0.940 | 0.808 | – | 1.00 / 0.94 / 0.88 | **kept** |  |
|  | same + 12 % overlap | 0.940 | 0.817 | – | 1.00 / 0.94 / 0.88 | not kept | R@5 equal, MRR +0.009 |
|  | same + heading path embedded | 0.920 | 0.804 | – | 1.00 / 0.90 / 0.86 | not kept | R@5 −0.020 |
|  | structured 128 tokens | 0.900 | 0.838 | – | 1.00 / 0.86 / 0.84 | not kept | R@5 −0.040 |
| 2 Embedder | all-MiniLM-L6-v2 (kept) | 0.940 | 0.808 | 0.940 | 1.00 / 0.94 / 0.88 | baseline | embed p95 8 ms |
|  | bge-small-en-v1.5, 384-token chunks | 0.953 | 0.877 | 0.953 | 1.00 / 0.98 / 0.88 | **not kept** (near miss) | R@5 +0.013 is below the +0.02 bar; MRR +0.069; embed p95 8 ms |
|  | snowflake-arctic-embed-s, 384-token chunks | 0.913 | 0.860 | 0.913 | 1.00 / 0.86 / 0.88 | not kept | worse |
| 3 Hybrid | dense only | 0.940 | 0.808 | 0.940 | 1.00 / 0.94 / 0.88 | baseline |  |
|  | BM25 only (diagnostic) | 0.880 | 0.783 | 0.880 | 0.92 / 0.82 / 0.90 | – |  |
|  | dense + BM25 (standard analyzer), RRF k=60 | 0.967 | 0.854 | 0.967 | 1.00 / 0.98 / 0.92 | kept | mongot ≈ 3 ms |
|  | dense + BM25 (identifier analyzer) | 0.967 | 0.874 | 0.967 | 1.00 / 0.98 / 0.92 | **kept** | R@5 tie, MRR +0.020 |
| 4 Reranker | none | 0.967 | 0.874 | 0.967 | 1.00 / 0.98 / 0.92 | baseline |  |
|  | ms-marco-MiniLM-L-6-v2, 20 candidates | 0.967 | 0.951 | 0.967 | 1.00 / 1.00 / 0.90 | **kept** | +66 ms p50 / +77 ms p95 (CPU) |
|  | bge-reranker-base, 20 candidates | 0.973 | 0.939 | 0.973 | 1.00 / 1.00 / 0.92 | not kept | +491 ms p50 / +638 ms p95; MRR lower than MiniLM |
| 5 Context | 5 chunks, no neighbours (kept) | 0.967 | 0.951 | 0.967 | 1.00 / 1.00 / 0.90 | **kept** (no change) | 763 tokens |
|  | 8 chunks + 1 neighbour each side | 0.967 | 0.951 | 0.973 | 1.00 / 1.00 / 0.90 | not kept | context recall +0.006 for 3.3× the tokens (2539) |
|  | 4 chunks, no neighbours | 0.967 | 0.951 | 0.967 | 1.00 / 1.00 / 0.90 | not kept | same recall, 20 % fewer tokens (613) |

| 6 Condensation (14 multi-turn items) | R@5 | MRR | verdict |
|---|---:|---:|---|
| none | 0.786 | 0.661 | raw follow-up question |
| llm | 0.929 | 0.929 | **kept**: v1's rewrite prompt over the last 4 messages |
| llm_full | 0.929 | 0.893 | not kept: stricter prompt, 6 messages |
| concat | 0.929 | 0.857 | not kept: last question + follow-up, no LLM call |
| oracle | 1.000 | 0.964 | the labelled standalone question (upper bound) |

What the steps say:
- **Structure-aware chunking** gave the first real gain (R@5 +0.033, MRR +0.042; RFC 9110 +0.06). Overlap and embedding the heading path did nothing measurable, so both are off (the heading path is still stored, and shown to the model as the `section` of each passage).
- **bge-small is the near miss.** Its recall gain (+0.013, one question) is under the bar even though MRR rose 0.069. The rule was set before the results, so MiniLM stays; switching is `EMBEDDER_MODEL` plus a re-ingest. nomic-embed-text was left out because it needs `trust_remote_code`.
- **Hybrid search** added +0.027 R@5 (httpx and RFC +0.04). The identifier analyzer (splits `snake_case`, `camelCase` and dotted names, keeps the whole token) tied on R@5 and cleared the bar on MRR by exactly 0.020, so it is kept; mongot accepts it (`wordDelimiterGraph`), which answers the open question in `architecture.md` §13.
- **The cross-encoder reranker** is the biggest single change for ranking: MRR 0.874 → 0.951, R@1 0.740 → 0.867, for about 70 ms. The larger bge reranker costs 7× the time for a worse MRR.
- **Context size and neighbouring chunks** changed nothing on this question set: context recall is 0.967 for every size, so it stays at 5 chunks. The recall metric is saturated here; 4 chunks would save 20 % of the prompt at the same recall, which matters for slow local models, but the rule says keep the default.
- **Condensation:** rewriting follow-up questions with the LLM is worth a lot (MRR 0.661 → 0.929) and nothing tried beats v1's prompt. The doubled-question bug is fixed (the question is saved after the history is read, so a first question no longer pays for a condensation call and the question appears once in the prompt).

### On the real stack (black-box, `v2-phase4`)

Same 90 questions, answered by Gemma 4 as in the earlier rows and judged by Gemma 4. All of retrieval, citations and the doubled-question fix are in this run.

| run | n | errors | R@5 | MRR | ctx recall | correct | faithful | refusal acc | false refusal | cite chunk prec | grounded | search p50 s | chat p50 s | chat p95 s |
|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| v1 baseline | 90 | 0 | 0.907 | 0.732 | 0.840 | 0.827 | 0.970 | 1.000 | 0.147 | – | – | 1.313 | 10.015 | 18.671 |
| v2 phase 3 | 90 | 1 | 0.919 | 0.765 | 0.851 | 0.872 | 0.988 | 1.000 | 0.095 | – | – | 0.602 | 9.719 | 21.761 |
| **v2 phase 4** | 90 | 5 | 0.964 | 0.948 | 0.921 | 0.957 | 0.986 | 1.000 | 0.014 | 0.857 | 0.986 | 1.120 | 6.813 | 15.977 |
| phase 4, llama3.1:8b (local) | 90 | 0 | 0.967 | 0.951 | 0.953 | 0.867 | 0.939 | 1.000 | 0.040 | 0.833 | 0.958 | 1.893 | 11.325 | 20.027 |
| phase 4, qwen2.5:7b (local) | 90 | 0 | 0.967 | 0.951 | 0.953 | 0.940 | 0.983 | 1.000 | 0.013 | 0.847 | 0.851 | 1.878 | 12.320 | 23.999 |

Without the judge (computed from the raw answers, `results/<label>/raw.jsonl`):

| run | answered | errors | context recall | grounded (answerable) | refused with the sentinel (unanswerable) | sentinel on answerable | cite chunk prec | chat p50 s | chat p95 s |
|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| v2-phase4 | 85 | 5 | 0.921 | 0.986 | 1.000 | 0.014 | 0.857 | 6.8 | 16.0 |
| v2-phase4-gen-llama3.1-8b | 90 | 0 | 0.953 | 0.959 | 1.000 | 0.027 | 0.829 | 11.3 | 20.0 |
| v2-phase4-gen-qwen2.5-7b | 90 | 0 | 0.953 | 0.851 | 1.000 | 0.013 | 0.847 | 12.3 | 24.0 |

Read these with care:
- **Gemini's free tier shaped the run.** Gemma 4 answered "503 high demand" to about two calls in three. The chat run needed 13 resume passes, and **5 multi-turn questions never got an answer** (counted in `errors`, excluded from the answer metrics); the judge needed fast 503 retries and still took hours. The local models had no such errors.
- **The judge is the generator** for the Gemma rows (Gemma 4 grades Gemma 4), and its labels were not hand-checked, as in the earlier baselines. The local-model rows are also judged by Gemma 4, which is a different model from their generator.
- **Citations are new in this phase:** `grounded` is the share of non-refused answers with at least one validated `[n]` marker; chunk citation precision counts a cited chunk if its own text holds an evidence quote (document-level precision is trivially 1.0 for the RFC). Earlier runs listed every retrieved source and have neither number.
- **The sentinel numbers are not the judge's refusals.** "Refused with the sentinel" counts answers that are exactly the refusal sentence; the judge also counts paraphrased refusals, so the false-refusal rate here is not comparable with the phase 3 column.
- **Search latency is dominated by Pinecone over this network** (about 610 ms median per query from the container; embedding 19 ms, reranking 20 chunks 119 ms, mongot 3 ms). The §11 target of 500 ms p95 was not met in phase 3 (0.65 s) and is not met now (1.3 s).
- **Every configuration was chosen on the same questions it is reported on**, so the lab numbers are optimistic by construction; a held-out question set is still missing. The multi-turn step has 14 items.
- Chat latency of the local models is whole-answer time on a MacBook Air (Ollama, Metal) with 4096 tokens of context; they were asked with the same 180 s timeout and the same prompt.

### Generator comparison (step 7)

The same final retrieval, prompt and citations, three generators; every row judged by Gemma 4. The two local models ran through Ollama on the Mac that runs the eval stack (4096 tokens of context, 180 s timeout).

- **Gemma 4 26B (hosted, free Gemini key)** is the most accurate and the best at citing (correctness 0.957, faithfulness 0.986, 98.6 % of answers cite a passage), and the fastest (6.8 s median). Its price is availability: the free tier refused two calls in three during this run, and 5 multi-turn questions never got an answer.
- **qwen2.5:7b-instruct** has the best local accuracy (0.940 / 0.983, 1.3 % false refusals) but cites only 85 % of its answers, so 15 % of its answers would show no sources.
- **llama3.1:8b** cites 96 % of its answers but is less accurate (0.867 / 0.939) and refuses 4 % of answerable questions.
- Neither local model produced a single error, and both answered every unanswerable question with the exact refusal sentence. They are 1.7× slower than the hosted model (11–12 s median for the whole answer; streaming in phase 5 changes how that feels).
- **Decision:** the default `LLM_MODEL` stays `llama3.1:8b`. qwen2.5 wins on accuracy and loses on the citations the product promises, so neither is a clear winner; with 90 questions and a judge that is also one of the contestants, the differences between them are within what this set can resolve. Gemma 4 or Gemini Flash is the hosted choice for the demo (phase 8).

The Pinecone privacy check over the phase 4 projects (872 vectors, 3 namespaces) found nothing but IDs and `document_id`, `version`, `ordinal` (`results/v2-phase4/privacy.json`). The stack runs were made before the final review fixes (embedder guard on ingestion, reranker failure handling, chunker fence handling, neighbour windows, refusal variants). They were not re-run: the fixes change code paths these runs did not use (neighbours were off, nothing failed to load) or rarely hit, but that is an argument, not a measurement.

## Phase 5 checks

Phase 5 added sources (sitemap, Git), threads and the answer stream, and changed no retrieval setting. These runs check that nothing got worse. All used the eval stack on the same Mac; answers came from `llama3.1:8b` through Ollama. They predate the final-review fixes (`0f345c2`..`c85fa29`), which changed stream error handling, sync reporting and the Git archive check, not retrieval.

### Retrieval regression

Gate: overall recall@5 and MRR within 0.013 (one question) of `v2-phase4-retrieval`, and no corpus loses more than 0.05 recall@5.

| label | projects | n | R@5 | MRR | handbook / httpx / rfc9110 R@5 | gate |
|---|---|---:|---:|---:|---|---|
| `v2-phase4-retrieval` | reference | 75 | 0.967 | 0.951 | 1.00 / 1.00 / 0.90 | – |
| `v2-phase5-retrieval` | the phase 4 projects, no re-ingest | 75 | 0.967 | 0.951 | 1.00 / 1.00 / 0.90 | passed |
| `v2-phase5-ingest-retrieval` | new projects: URL sources (schedule `off`) and PDF uploads | 75 | 0.967 | 0.951 | 1.00 / 1.00 / 0.90 | passed |

The privacy check over the re-ingested projects (872 vectors, 3 namespaces) found 0 violations (`results/v2-phase5-ingest-retrieval/privacy.json`).

The first re-ingest of the httpx corpus failed on all 20 pages: from this network the TLS handshake to one of the four addresses of `raw.githubusercontent.com`, the one the resolver listed first, was reset or timed out, from the host as well as from the containers. The corpus was ingested again into a new project while the worker container had a temporary hosts entry for another of those addresses (removed afterwards). The app tries only the first address that accepts a TCP connection, so one broken edge like this fails the page.

### Streaming chat (`v2-phase5-stream`)

The 30 handbook questions through threads and the answer stream, against the handbook rows of `v2-phase4-gen-llama3.1-8b` (same model and retrieval, non-streaming API).

| run | n | errors | correct | faithful | grounded | refusal acc | false refusal | cite chunk prec | chat p50 s | chat p95 s | ttft p50 s | ttft p95 s |
|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| phase 4, handbook rows | 30 | 0 | 0.960 | 0.978 | 0.958 | 1.000 | 0.040 | 0.957 | 9.7 | 14.4 | – | – |
| `v2-phase5-stream` | 30 | 0 | 0.940 | 0.986 | 0.958 | 1.000 | 0.040 | 1.000 | 12.8 | 20.3 | 8.5 | 12.3 |

- **Quality is unchanged within noise.** The correctness difference is one answer judged partial instead of correct. Generation uses temperature 0.2, so only 16 of the 30 final answers are word for word the same as in phase 4.
- **The time to first token target is not met:** `architecture.md` §11 asks for p95 below 6 s with a local 8B model; this run measured 12.3 s (p50 8.5 s). Time to first token includes retrieval (search p50 1.7 s in this run). In one traced question from the smoke test (12.0 s to the first token), retrieval took about 2.2 s (dense query 1.25 s, reranking 0.84 s) and Ollama logged 9.6 s of prompt evaluation for 709 tokens (74 tokens/s) and 8.5 tokens/s of generation. The Mac was on battery with Low Power Mode on, which probably slowed it; the run was not repeated on mains power, so whether the target is met there is unknown. Whole-answer time is also higher than in phase 4, whose power state was not recorded.

### Real-world smoke test

A scratch project on the eval stack, created and deleted through the API.

- A sitemap source for `www.python-httpx.org` (`max_pages: 15`) and a Git source for `github.com/encode/httpx` (`paths: ["docs"]`, `max_files: 15`) each produced 15 ready documents; both were done after 67 s.
- One streamed question was answered with citations to `docs/advanced/timeouts.md`; its trace listed the hybrid candidates, timings, models and token counts.
- Syncing both again indexed nothing new. Git reported 15 `unchanged` and queued nothing. The 15 sitemap pages were fetched again and returned to `ready` with the same `active_version` and `content_hash`.
- A thumbs down was exported by `make feedback-export` as one draft item, which the dataset loader refuses as intended.
- The project's 399 vectors held no metadata beyond the allowed keys. After deleting the project, its MongoDB rows and vectors were gone.
- GitHub's archive response (`codeload.github.com`) had `Content-Type: application/x-gzip` and no `Content-Encoding`, which the Git reader relies on: the fetcher would decompress an encoded body before the reader saw it. GitLab was not tried.

Read these with care: the judge is Gemma 4 (`gemma-4-26b-a4b-it`) and was not hand-checked; the stream run covers one corpus with 30 questions; the smoke test is a single run against two live sites that will change.

## Phase 7 check

Phase 7 added workspaces, access tokens, the MCP server, telemetry and the audit log, and changed no retrieval setting. One retrieval-only run on the phase 5 eval projects (`EVAL_STATE_FILE=.state-p5.json`) checks that nothing got worse.

| label | n | R@1 | R@3 | R@5 | R@10 | MRR | handbook / httpx / rfc9110 R@5 | errors |
|---|---:|---:|---:|---:|---:|---:|---|---:|
| `v2-phase7-retrieval` | 75 | 0.867 | 0.953 | 0.967 | 0.967 | 0.951 | 1.00 / 1.00 / 0.90 | 0 |

Same as `v2-phase4-retrieval`: recall@5 0.967 and MRR 0.951. Search latency p50 0.74 s, p95 1.10 s. The pinned fetcher was also run against the public httpx sitemap (5 pages) and the `encode/httpx` repository (5 files) with no errors; that exercised discovery only, not the worker ingest.

## Tests
`cd eval && ../backend/.venv/bin/pytest -q` checks the harness against a fake API, and checks that every evidence quote appears verbatim in its corpus snapshot, that every unanswerable question's key terms are absent from its corpus, and that the handbook PDFs match their Markdown sources. CI runs these on every push.
