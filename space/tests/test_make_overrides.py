import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import make_overrides  # noqa: E402


def test_differing_versions_and_backend_only_packages_are_overrides():
    space = {"mcp": "1.30.0", "pydantic": "2.12.5", "gradio": "6.33.0", "same": "1.0"}
    backend = {"mcp": "2.3.0", "pydantic": "2.14.4", "mcp-types": "0.2.0", "same": "1.0"}
    assert make_overrides.overrides(space, backend) == {
        "mcp": "2.3.0",
        "mcp-types": "0.2.0",
        "pydantic": "2.14.4",
    }


def test_space_only_packages_are_never_overrides():
    assert make_overrides.overrides({"gradio": "6.33.0"}, {}) == {}


def test_read_pins_normalises_names_and_skips_comments(tmp_path):
    lock = tmp_path / "lock.txt"
    lock.write_text(
        "# c\nPyDantic_Core==2.41.5\n    # via x\nfoo>=1\nbar==1.0 ; python_version>'3'\n"
    )
    assert make_overrides.read_pins(str(lock)) == {"pydantic-core": "2.41.5", "bar": "1.0"}
