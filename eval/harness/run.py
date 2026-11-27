"""The run stage: ask every question over HTTP and record what came back."""

import json
import time
from collections.abc import Callable, Iterable, Iterator
from pathlib import Path

from harness.client import ApiClient, ApiError
from harness.dataset import Item

# v1 returned these as ordinary answers when the LLM call failed (kept for old raw files; the
# stream reports a failure as an `error` event).
_V1_ERROR_PREFIX = "I'm sorry,"
_V1_ERROR_ANSWER = "An error occurred while communicating with the AI model."


def _llm_failed(answer: str) -> bool:
    return answer.startswith(_V1_ERROR_PREFIX) or answer == _V1_ERROR_ANSWER


class Pacer:
    """Keeps at least `interval_s` between the starts of successive calls to `wait`."""

    def __init__(
        self,
        interval_s: float,
        sleep: Callable[[float], None] = time.sleep,
        clock: Callable[[], float] = time.monotonic,
    ):
        self._interval = interval_s
        self._sleep = sleep
        self._clock = clock
        self._last: float | None = None

    def wait(self) -> None:
        if self._last is not None:
            remaining = self._interval - (self._clock() - self._last)
            if remaining > 0:
                self._sleep(remaining)
        self._last = self._clock()


def _cited_sources(citations: list[dict]) -> list[dict]:
    """The distinct documents/pages a turn cited, as v1's `sources` listed them."""
    sources: list[dict] = []
    for citation in citations:
        source = {k: citation.get(k) for k in ("label", "url", "page")}
        if source not in sources:
            sources.append(source)
    return sources


def run_item(
    client: ApiClient,
    item: Item,
    project_id: str,
    top_k: int,
    *,
    chat: bool = True,
    pace: Callable[[], None] = lambda: None,
) -> dict:
    """One thread per item: its turns are asked in order, then the thread is deleted."""
    record = {
        "item_id": item.id,
        "corpus": item.corpus,
        "type": item.type,
        "search": None,
        "turns": [],
        "error": None,
    }
    thread_id = None
    try:
        if chat:
            thread_id = client.create_thread(project_id)
        results, latency = client.search(project_id, item.standalone, top_k)
        record["search"] = {"query": item.standalone, "results": results, "latency_s": latency}
        for question in item.turns if chat else ():
            pace()
            reply, latency, ttft = client.send_message(thread_id, question)
            answer = reply.get("content", "")
            citations = reply.get("citations") or []
            record["turns"].append(
                {
                    "question": question,
                    "answer": answer,
                    "sources": _cited_sources(citations),
                    "contexts": reply.get("contexts") or [],
                    "citations": citations,
                    "grounded": reply.get("grounded"),
                    "query": reply.get("query"),
                    "latency_s": latency,
                    "ttft_s": ttft,
                }
            )
            if reply.get("error"):
                failure = reply["error"]
                record["error"] = f"llm error: {failure['code']}: {failure['message']}"
                break
            if _llm_failed(answer):  # raw files from v1 runs
                record["error"] = f"llm error: {answer[:120]}"
                break
    except ApiError as exc:
        record["error"] = str(exc)
    finally:
        if thread_id is not None:
            try:
                client.delete_thread(thread_id)
            except ApiError:
                pass  # the eval project's teardown removes leftover threads
    return record


def load_done(raw_path: Path) -> list[dict]:
    """Records from an earlier run that finished without error (errored ones get re-asked)."""
    if not raw_path.exists():
        return []
    records = (json.loads(line) for line in raw_path.read_text().splitlines())
    return [r for r in records if not r["error"]]


def run_items(
    client: ApiClient,
    items: Iterable[Item],
    state: dict[str, str],
    top_k: int = 10,
    *,
    chat: bool = True,
    chat_interval_s: float = 0.0,
    sleep: Callable[[float], None] = time.sleep,
    clock: Callable[[], float] = time.monotonic,
) -> Iterator[dict]:
    pacer = Pacer(chat_interval_s, sleep, clock)
    for item in items:
        yield run_item(client, item, state[item.corpus], top_k, chat=chat, pace=pacer.wait)
