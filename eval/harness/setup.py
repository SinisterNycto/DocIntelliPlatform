"""The setup and teardown stages: one ingested project per corpus.

Project ids are kept in eval/.state.json, so reruns reuse what is already ingested.
"""

import json
import time
from collections.abc import Callable
from pathlib import Path

from harness.client import ApiClient, ApiError
from harness.dataset import Corpus, CorpusDoc, Item

# v1 reported finished documents as "completed", v2 as "ready".
TERMINAL_OK = frozenset({"completed", "ready"})
TERMINAL_FAILED = "failed"


class SetupError(Exception):
    pass


def pdf_path(doc: CorpusDoc, cache_dir: Path, corpora_dir: Path) -> Path:
    path = cache_dir / doc.filename if doc.sha256 else corpora_dir / doc.location
    if not path.is_file():
        raise SetupError(f"{doc.filename}: missing {path}; run `python -m tools.fetch_corpora`")
    return path


def _project_ready(client: ApiClient, project_id: str, corpus: Corpus) -> bool | None:
    """True if every doc is ingested, False if the project exists but isn't, None if gone."""
    try:
        documents = client.list_documents(project_id)
    except ApiError as exc:
        if exc.status == 404:
            return None
        raise
    done = [d for d in documents if d.get("status") in TERMINAL_OK]
    return len(documents) == len(corpus.docs) and len(done) == len(documents)


def _wait(
    poll: Callable[[], bool | str],
    what: Callable[[], str],
    poll_s: float,
    timeout_s: float,
    sleep: Callable[[float], None],
    clock: Callable[[], float],
) -> None:
    deadline = clock() + timeout_s
    while not poll():
        if clock() >= deadline:
            raise SetupError(f"timed out after {timeout_s:.0f}s waiting for {what()}")
        sleep(poll_s)


def _ingest_corpus(
    client: ApiClient,
    corpus: Corpus,
    on_created: Callable[[str], None],
    probe: str,
    cache_dir: Path,
    corpora_dir: Path,
    poll_s: float,
    timeout_s: float,
    sleep: Callable[[float], None],
    clock: Callable[[], float],
    project_name: str,
) -> str:
    paths = {d.doc: pdf_path(d, cache_dir, corpora_dir) for d in corpus.docs if d.kind == "pdf"}
    project_id = client.create_project(project_name)
    on_created(project_id)
    for doc in corpus.docs:
        if doc.kind == "url":
            client.ingest_url(project_id, doc.location)
        else:
            client.upload_pdf(project_id, paths[doc.doc], doc.filename)

    latest: list[dict] = []

    def ingested() -> bool:
        latest[:] = client.list_documents(project_id)
        for document in latest:
            if document.get("status") == TERMINAL_FAILED:
                reason = (document.get("error") or {}).get("message") or "unknown error"
                raise SetupError(f"{document.get('filename')}: {reason}")
        complete = len(latest) == len(corpus.docs) and all(
            d.get("status") in TERMINAL_OK for d in latest
        )
        if not complete:
            # A page's document only exists once its source's sync has run; a failed sync would
            # otherwise look like a timeout.
            for source in client.list_sources(project_id):
                sync = source.get("sync") or {}
                if sync.get("status") == "failed":
                    reason = (sync.get("error") or {}).get("message") or "unknown error"
                    raise SetupError(f"{(source.get('config') or {}).get('url')}: {reason}")
        return complete

    def unfinished() -> str:
        names = [d.get("filename") for d in latest if d.get("status") not in TERMINAL_OK]
        return "ingestion of " + ", ".join(str(n) for n in names)

    _wait(ingested, unfinished, poll_s, timeout_s, sleep, clock)
    # Vectors become queryable a little after the upsert; poll instead of sleeping blindly.
    _wait(
        lambda: bool(client.search(project_id, probe, 1)[0]),
        lambda: f"search results in project {project_name}",
        poll_s,
        timeout_s,
        sleep,
        clock,
    )
    return project_id


def setup(
    client: ApiClient,
    corpora: list[Corpus],
    items: list[Item],
    state_path: Path,
    cache_dir: Path,
    corpora_dir: Path,
    *,
    poll_s: float = 5,
    timeout_s: float = 900,
    sleep: Callable[[float], None] = time.sleep,
    clock: Callable[[], float] = time.monotonic,
    log: Callable[[str], None] = print,
    project_suffix: str = "",
) -> dict[str, str]:
    state: dict[str, str] = json.loads(state_path.read_text()) if state_path.exists() else {}

    def save(corpus_name: str, project_id: str) -> None:
        state[corpus_name] = project_id
        state_path.write_text(json.dumps(state, indent=2) + "\n")

    for corpus in corpora:
        project_id = state.get(corpus.name)
        if project_id:
            ready = _project_ready(client, project_id, corpus)
            if ready:
                log(f"{corpus.name}: reusing project {project_id}")
                continue
            if ready is False:
                log(f"{corpus.name}: project {project_id} is incomplete, replacing it")
                client.delete_project(project_id)
        probe = next(
            i.standalone for i in items if i.corpus == corpus.name and i.type != "unanswerable"
        )
        log(f"{corpus.name}: ingesting {len(corpus.docs)} documents")
        _ingest_corpus(
            client,
            corpus,
            lambda pid, name=corpus.name: save(name, pid),
            probe,
            cache_dir,
            corpora_dir,
            poll_s,
            timeout_s,
            sleep,
            clock,
            f"eval-{corpus.name}{project_suffix}",
        )
    return state


def teardown(client: ApiClient, state_path: Path) -> None:
    if not state_path.exists():
        return
    for project_id in json.loads(state_path.read_text()).values():
        try:
            client.delete_project(project_id)
        except ApiError as exc:
            if exc.status != 404:
                raise
    state_path.unlink()
