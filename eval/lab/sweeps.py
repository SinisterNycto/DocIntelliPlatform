"""Named sweeps: lists of configurations run by `python -m lab sweep <name>`."""

from lab.config import LabConfig

SWEEPS: dict[str, list[LabConfig]] = {
    "baseline": [LabConfig(name="baseline")],
}
