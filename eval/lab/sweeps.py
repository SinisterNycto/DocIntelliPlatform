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


SWEEPS: dict[str, list[LabConfig]] = {
    "baseline": [LabConfig(name="baseline")],
    "step1-chunking": _chunking_grid(),
}
