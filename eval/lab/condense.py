"""Step 6: how a follow-up question becomes a search query, measured on the multi-turn items.

Histories come from a real stack run (`results/v2-phase3/raw.jsonl`): the earlier turns' questions
and the answers the system gave, so the rewrite sees what a user's chat would have held.
"""

import asyncio
import json
import time
from collections.abc import Callable
from pathlib import Path
from types import SimpleNamespace

from app.ports import Embedder, LLMProvider
from app.rag.condense import condense

from harness.dataset import Corpus, Item
from harness.report import summarize
from lab.config import LabConfig
from lab.corpus import LabDoc
from lab.embeddings import EmbeddingCache
from lab.pipeline import TOP_K, LabIndex, _record

STRATEGIES = ("none", "llm", "llm_full", "concat", "oracle")
LLM_STRATEGIES = ("llm", "llm_full")
LAB_TIMEOUT_S = 60.0  # rewrite quality is measured here, not the 5 s production timeout


class _TrackedLLM:
    """Notes that a call failed: `condense` swallows provider errors and falls back to the raw
    question, which the lab must not mistake for a rewrite."""

    def __init__(self, llm: LLMProvider):
        self._llm = llm
        self.model = llm.model
        self.failed = False

    async def complete(self, messages, max_tokens: int = 2048, temperature: float = 0.2) -> str:
        try:
            return await self._llm.complete(messages, max_tokens, temperature)
        except Exception:
            self.failed = True
            raise


def build_histories(records: list[dict]) -> dict[str, list[dict]]:
    """Per multi-turn item: the chat history before its final turn, oldest first."""
    histories: dict[str, list[dict]] = {}
    for record in records:
        turns = record.get("turns") or []
        if record.get("type") != "multi_turn" or record.get("error") or len(turns) < 2:
            continue
        history: list[dict] = []
        for turn in turns[:-1]:
            history.append({"role": "user", "content": turn["question"]})
            history.append({"role": "assistant", "content": turn["answer"]})
        histories[record["item_id"]] = history
    return histories


def load_histories(raw_path: Path) -> dict[str, list[dict]]:
    return build_histories([json.loads(line) for line in raw_path.read_text().splitlines()])


def run_condense(
    items: list[Item],
    corpora: list[Corpus],
    load: Callable[[Corpus], list[LabDoc]],
    embedder: Embedder,
    cache: EmbeddingCache,
    config: LabConfig,
    histories: dict[str, list[dict]],
    llm: LLMProvider | None,
    query_cache_path: Path,
    llm_interval_s: float = 0.0,
    retry_sleep: Callable[[float], None] = time.sleep,
    max_attempts: int = 12,
    retry_wait_s: float = 20.0,
) -> list[dict]:
    """One row per strategy over the multi-turn items that have a recorded history."""
    multi = [i for i in items if i.type == "multi_turn" and i.id in histories]
    indexes = {
        c.name: LabIndex.build(config, load(c), embedder, cache)
        for c in corpora
        if any(i.corpus == c.name for i in multi)
    }
    saved: dict[str, str] = (
        json.loads(query_cache_path.read_text()) if query_cache_path.exists() else {}
    )
    model = getattr(llm, "model", "none")
    tracked = _TrackedLLM(llm) if llm is not None else None
    services = SimpleNamespace(llm=tracked)

    def query_for(strategy: str, item: Item) -> str:
        question = item.turns[-1]
        if strategy == "oracle":
            return item.standalone
        key = f"{model}|{strategy}|{item.id}"
        if strategy in LLM_STRATEGIES and key in saved:
            return saved[key]
        if strategy in LLM_STRATEGIES and llm_interval_s:
            time.sleep(llm_interval_s)
        for attempt in range(1, max_attempts + 1):
            if tracked is not None:
                tracked.failed = False
            query = asyncio.run(
                condense(services, question, histories[item.id], strategy, timeout_s=LAB_TIMEOUT_S)
            )
            tracked_failed = tracked is not None and tracked.failed
            if not tracked_failed:
                break
            if attempt < max_attempts:
                retry_sleep(min(retry_wait_s * attempt, 60.0))
        else:
            raise RuntimeError(f"gave up on {strategy} for {item.id}: the LLM kept failing")
        if strategy in LLM_STRATEGIES:
            saved[key] = query
            query_cache_path.parent.mkdir(parents=True, exist_ok=True)
            query_cache_path.write_text(json.dumps(saved, indent=2))
        return query

    rows = []
    by_id = {i.id: i for i in items}
    for strategy in STRATEGIES:
        records, unchanged = [], 0
        for item in multi:
            query = query_for(strategy, item)
            unchanged += query == item.turns[-1]
            start = time.perf_counter()
            hits = indexes[item.corpus].search(query, TOP_K)
            records.append(_record(item, hits, time.perf_counter() - start, query))
        rows.append(
            {
                "config": {"name": strategy},
                "summary": summarize(records, by_id, corpora),
                "extra": {"queries_equal_to_the_question": float(unchanged)},
            }
        )
    return rows
