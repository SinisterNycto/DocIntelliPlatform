from lab.sweeps import SWEEPS


def test_sweeps_are_well_formed():
    assert "baseline" in SWEEPS
    for name, configs in SWEEPS.items():
        names = [c.name for c in configs]
        assert len(names) == len(set(names)), f"duplicate config names in {name}"
        assert configs, f"sweep {name} is empty"


def test_merge_rows_replaces_by_config_name_and_keeps_order():
    from lab.table import merge_rows

    old = [{"config": {"name": "a"}, "v": 1}, {"config": {"name": "b"}, "v": 1}]
    new = [{"config": {"name": "b"}, "v": 2}, {"config": {"name": "c"}, "v": 2}]

    assert merge_rows(old, new) == [
        {"config": {"name": "a"}, "v": 1},
        {"config": {"name": "b"}, "v": 2},
        {"config": {"name": "c"}, "v": 2},
    ]
    assert merge_rows([], new) == new
