"""Hand check of the judge: sample 20 judged items, compare with human labels."""

import csv
import json
import random
from pathlib import Path

from harness.dataset import Item

FIELDS = [
    "item_id",
    "question",
    "reference",
    "answer",
    "judge_label",
    "judge_refusal",
    "human_label",
    "human_refusal",
]
LABELS = ("correct", "partial", "incorrect")
MIN_PER_STRATUM = 3


def make_sheet(
    judged_path: Path, out_csv: Path, items: dict[str, Item], n: int = 20, seed: int = 2
) -> None:
    records = [json.loads(line) for line in judged_path.read_text().splitlines()]
    judged = [r for r in records if "judge" in r]
    rng = random.Random(seed)  # noqa: S311 - sampling, not security
    picked: list[dict] = []
    for stratum in ("unanswerable", "multi_turn"):
        pool = [r for r in judged if items[r["item_id"]].type == stratum]
        picked += rng.sample(pool, min(MIN_PER_STRATUM, len(pool)))
    rest = [r for r in judged if r not in picked]
    picked += rng.sample(rest, min(n - len(picked), len(rest)))
    picked.sort(key=lambda r: r["item_id"])

    with out_csv.open("w", newline="") as f:
        writer = csv.DictWriter(f, fieldnames=FIELDS)
        writer.writeheader()
        for record in picked:
            item = items[record["item_id"]]
            verdict = record["judge"]["correctness"]
            writer.writerow(
                {
                    "item_id": item.id,
                    "question": item.standalone,
                    "reference": item.answer or "(unanswerable: should decline)",
                    "answer": record["turns"][-1]["answer"],
                    "judge_label": verdict["label"],
                    "judge_refusal": str(verdict["is_refusal"]).lower(),
                    "human_label": "",
                    "human_refusal": "",
                }
            )


def _flag(value: str) -> bool:
    return value.strip().lower() in ("true", "yes", "y", "1")


def agreement(sheet: Path) -> dict:
    rows = list(csv.DictReader(sheet.open(newline="")))
    for row in rows:
        if row["human_label"].strip() not in LABELS:
            raise ValueError(f"row {row['item_id']}: human_label must be one of {LABELS}")
    n = len(rows)
    judge = [r["judge_label"].strip() for r in rows]
    human = [r["human_label"].strip() for r in rows]
    observed = sum(j == h for j, h in zip(judge, human, strict=True)) / n
    expected = sum((judge.count(label) / n) * (human.count(label) / n) for label in LABELS)
    kappa = 1.0 if expected == 1 else (observed - expected) / (1 - expected)
    refusal = sum(_flag(r["judge_refusal"]) == _flag(r["human_refusal"]) for r in rows) / n
    return {
        "n": n,
        "label_agreement": observed,
        "refusal_agreement": refusal,
        "cohen_kappa": kappa,
    }
