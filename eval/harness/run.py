"""The run stage: ask every question over HTTP and record what came back."""

import json
from collections.abc import Iterable, Iterator
from pathlib import Path

from harness.client import ApiClient, ApiError
from harness.dataset import Item

# v1 returns these as ordinary answers when the LLM call fails (pipeline.py).
_V1_ERROR_PREFIX = "I'm sorry,"
_V1_ERROR_ANSWER = "An error occurred while communicating with the AI model."


def _llm_failed(answer: str) -> bool:
    return answer.startswith(_V1_ERROR_PREFIX) or answer == _V1_ERROR_ANSWER


def run_item(
    client: ApiClient, item: Item, project_id: str, top_k: int, *, chat: bool = True
) -> dict:
    record = {
        "item_id": item.id,
        "corpus": item.corpus,
        "type": item.type,
        "search": None,
        "turns": [],
        "error": None,
    }
    try:
        if chat:
            client.clear_chat(project_id)
        results, latency = client.search(project_id, item.standalone, top_k)
        record["search"] = {"query": item.standalone, "results": results, "latency_s": latency}
        for question in item.turns if chat else ():
            reply, latency = client.chat(project_id, question)
            answer = reply.get("content", "")
            record["turns"].append(
                {
                    "question": question,
                    "answer": answer,
                    "sources": reply.get("sources") or [],
                    "contexts": reply.get("contexts") or [],
                    "latency_s": latency,
                }
            )
            if _llm_failed(answer):
                record["error"] = f"llm error: {answer[:120]}"
                break
    except ApiError as exc:
        record["error"] = str(exc)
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
) -> Iterator[dict]:
    for item in items:
        yield run_item(client, item, state[item.corpus], top_k, chat=chat)
