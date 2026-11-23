"""Named sweeps: lists of configurations run by `python -m lab sweep <name>`."""

from lab.config import LabConfig


def _chunking_grid() -> list[LabConfig]:
    """Phase 4 step 1: legacy vs structured chunking, MiniLM only (it truncates beyond 254
    tokens, so sizes above 256 wait for the embedder sweep)."""
    configs = [LabConfig(name="legacy")]
    for size in (128, 192, 256):
        for overlap_pct in (0, 12):
            for headings in (True, False):
                configs.append(
                    LabConfig(
                        name=f"s{size}-o{overlap_pct}-h{int(headings)}",
                        chunking="structured",
                        chunk_tokens=size,
                        overlap_tokens=size * overlap_pct // 100,
                        embed_headings=headings,
                    )
                )
    return configs


def _embedder_grid() -> list[LabConfig]:
    """Phase 4 step 2: the registered embedders x chunk size, on the step 1 winner (structured,
    no overlap, headings not embedded). A size above the model's limit is capped to it."""
    models = {
        "minilm-l6": ("sentence-transformers/all-MiniLM-L6-v2", (256,)),
        "bge-small": ("BAAI/bge-small-en-v1.5", (256, 384, 512)),
        "arctic-s": ("Snowflake/snowflake-arctic-embed-s", (256, 384, 512)),
    }
    return [
        LabConfig(
            name=f"{slug}-s{size}",
            chunking="structured",
            embedder=model,
            chunk_tokens=size,
            embed_headings=False,
        )
        for slug, (model, sizes) in models.items()
        for size in sizes
    ]


# The configuration kept so far: the baseline each later sweep varies one step of. Updated after
# every keep decision (see docs/superpowers/plans/2026-11-23-phase-4-retrieval.md).
KEPT = LabConfig(
    name="kept",
    chunking="structured",
    chunk_tokens=256,
    embed_headings=False,
    lexical="identifier",
    reranker="cross-encoder/ms-marco-MiniLM-L-6-v2",
    rerank_candidates=20,
)


def _hybrid_grid() -> list[LabConfig]:
    """Phase 4 step 3: dense only, lexical only (diagnostic), and hybrid with each analyzer."""

    def variant(name: str, **changes) -> LabConfig:
        update = {"name": name, "lexical": "off", "reranker": "", **changes}
        return KEPT.model_copy(update=update)

    return [
        variant("dense"),
        variant("bm25-standard-only", lexical="standard", dense=False),
        variant("hybrid-standard", lexical="standard"),
        variant("hybrid-identifier", lexical="identifier"),
        variant("hybrid-standard-c20", lexical="standard", candidates=20),
        variant("hybrid-identifier-c20", lexical="identifier", candidates=20),
    ]


def _rerank_grid() -> list[LabConfig]:
    """Phase 4 step 4: no reranker vs two cross-encoders, over a window of 20 or 30 candidates."""
    models = {
        "ce-minilm": "cross-encoder/ms-marco-MiniLM-L-6-v2",
        "bge-rerank": "BAAI/bge-reranker-base",
    }
    configs = [KEPT.model_copy(update={"name": "none", "reranker": ""})]
    for slug, model in models.items():
        for window in (20, 30):
            update = {"name": f"{slug}-w{window}", "reranker": model, "rerank_candidates": window}
            configs.append(KEPT.model_copy(update=update))
    return configs


def _context_grid() -> list[LabConfig]:
    """Phase 4 step 5: how many chunks go in the prompt, and whether neighbours come along."""
    return [
        KEPT.model_copy(update={"name": f"ctx{n}-r{r}", "context_chunks": n, "neighbour_radius": r})
        for n in (4, 5, 6, 8)
        for r in (0, 1)
    ]


SWEEPS: dict[str, list[LabConfig]] = {
    "baseline": [LabConfig(name="baseline")],
    "step1-chunking": _chunking_grid(),
    "step2-embedder": _embedder_grid(),
    "step3-hybrid": _hybrid_grid(),
    "step4-rerank": _rerank_grid(),
    "step5-context": _context_grid(),
}
