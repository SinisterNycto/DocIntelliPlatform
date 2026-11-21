# Eval corpora

Three corpora, one eval project each. `manifest.json` lists every document: the stable
`doc` key that labels refer to, how it is ingested (`url` or `pdf` upload), and the
`snapshot` text that evidence quotes are validated against.

| Corpus | What | Ingested as | Snapshot | License |
|---|---|---|---|---|
| `httpx` | 20 pages of the httpx docs, pinned to commit `7cff5f79bc78649bbcd3fd9aa7a74c86e0f63016` of [encode/httpx](https://github.com/encode/httpx) | URLs (`raw.githubusercontent.com/.../<sha>/docs/...md`), so v1 fetches them through its Jina path | the same Markdown files, in `httpx/` | BSD-3-Clause, © Encode OSS Ltd |
| `rfc9110` | RFC 9110, HTTP Semantics (June 2022), 194 pages | PDF upload of `https://www.rfc-editor.org/rfc/rfc9110.pdf` (sha256 pinned; downloaded to `eval/.cache/` by `python -m tools.fetch_corpora`, not committed) | the official plain-text RFC, `rfc9110/rfc9110.txt` | IETF Trust Legal Provisions; the RFC is reproduced unmodified with its copyright notice |
| `handbook` | Employee handbook and 7 runbooks/policies for **Pellucid Owl Systems**, a company invented for this eval | PDF uploads, rendered from the Markdown by `python -m tools.render_handbook` | the Markdown sources in `handbook/` | MIT, part of this repository |

## Why these three
- **httpx**: a real Markdown doc site full of code identifiers (`max_keepalive_connections`, `httpx.Limits`), the kind of exact terms phase 4's hybrid search targets.
- **RFC 9110**: one long, dense technical PDF that tests retrieval over hundreds of chunks.
- **handbook**: every fact (amounts, durations, tool names, people) is made up, so no LLM can answer from training data. Only retrieval can get these right (D13). The people and the company are fictional.

## Changing a corpus
Edit the snapshot (or the Markdown, then re-render the PDFs) and rerun `pytest` in `eval/`. `tests/test_questions.py` fails if any evidence quote no longer appears in its snapshot. A PDF that no longer matches its Markdown fails `tests/test_corpora.py`.
