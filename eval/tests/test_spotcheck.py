import csv
import json

import pytest

from harness.spotcheck import agreement, make_sheet
from tests.records import FILLER, make_item, make_record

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


def write_sheet(path, rows):
    with path.open("w", newline="") as f:
        writer = csv.DictWriter(f, fieldnames=FIELDS)
        writer.writeheader()
        for item_id, judge_label, human_label in rows:
            writer.writerow(
                {
                    "item_id": item_id,
                    "judge_label": judge_label,
                    "judge_refusal": "false",
                    "human_label": human_label,
                    "human_refusal": "false",
                }
            )


def test_agreement_kappa(tmp_path):
    sheet = tmp_path / "s.csv"
    write_sheet(
        sheet,
        [
            ("a", "correct", "correct"),
            ("b", "correct", "partial"),
            ("c", "incorrect", "incorrect"),
            ("d", "partial", "partial"),
        ],
    )

    result = agreement(sheet)

    # p_o = 3/4; p_e = .5*.25 + .25*.25 + .25*.5 = .3125; kappa = .4375 / .6875
    assert result["n"] == 4
    assert result["label_agreement"] == 0.75
    assert result["refusal_agreement"] == 1.0
    assert result["cohen_kappa"] == pytest.approx(0.4375 / 0.6875)


def test_agreement_requires_human_labels(tmp_path):
    sheet = tmp_path / "s.csv"
    write_sheet(sheet, [("a", "correct", "correct"), ("b", "correct", "")])

    with pytest.raises(ValueError, match="b"):
        agreement(sheet)


def test_make_sheet_is_stratified(tmp_path):
    items = {}
    records = []
    for n in range(30):
        kind = ["single_hop", "unanswerable", "multi_turn"][n % 3] if n < 12 else "single_hop"
        extra = {"turns": ["a?", "b?"], "standalone": "a b?"} if kind == "multi_turn" else {}
        item = make_item(f"i{n}", kind, **extra)
        items[item.id] = item
        records.append(make_record(item, [FILLER]))
    judged = tmp_path / "judged.jsonl"
    judged.write_text("".join(json.dumps(r) + "\n" for r in records))

    make_sheet(judged, tmp_path / "sheet.csv", items, n=20, seed=2)

    rows = list(csv.DictReader((tmp_path / "sheet.csv").open()))
    kinds = [items[r["item_id"]].type for r in rows]
    assert len(rows) == 20
    assert kinds.count("unanswerable") >= 3
    assert kinds.count("multi_turn") >= 3
    assert all(r["human_label"] == "" for r in rows)
    assert rows[0]["judge_label"] == "correct"
