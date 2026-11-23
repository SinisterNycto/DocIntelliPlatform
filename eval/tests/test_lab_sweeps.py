from lab.sweeps import SWEEPS


def test_sweeps_are_well_formed():
    assert "baseline" in SWEEPS
    for name, configs in SWEEPS.items():
        names = [c.name for c in configs]
        assert len(names) == len(set(names)), f"duplicate config names in {name}"
        assert configs, f"sweep {name} is empty"
