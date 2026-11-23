import json

from lab.condense import build_histories, load_histories

RAW = [
    {
        "item_id": "x-multi_turn-01",
        "type": "multi_turn",
        "turns": [
            {"question": "How do I set timeouts?", "answer": "Pass a Timeout."},
            {"question": "And the pool?", "answer": "Use PoolTimeout."},
            {"question": "What is the default?", "answer": "5 seconds."},
        ],
        "error": None,
    },
    {
        "item_id": "x-single_hop-01",
        "type": "single_hop",
        "turns": [{"question": "q", "answer": "a"}],
    },
    {"item_id": "x-multi_turn-02", "type": "multi_turn", "turns": [], "error": "api error"},
]


def test_final_turn_history_is_everything_before_it():
    histories = build_histories(RAW)

    assert list(histories) == ["x-multi_turn-01"]  # single-turn and errored items are skipped
    assert histories["x-multi_turn-01"] == [
        {"role": "user", "content": "How do I set timeouts?"},
        {"role": "assistant", "content": "Pass a Timeout."},
        {"role": "user", "content": "And the pool?"},
        {"role": "assistant", "content": "Use PoolTimeout."},
    ]


def test_load_histories_reads_a_raw_jsonl(tmp_path):
    path = tmp_path / "raw.jsonl"
    path.write_text("\n".join(json.dumps(r) for r in RAW) + "\n")

    assert set(load_histories(path)) == {"x-multi_turn-01"}
