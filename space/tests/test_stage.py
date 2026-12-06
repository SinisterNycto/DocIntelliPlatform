import re
import subprocess
from pathlib import Path

SPACE = Path(__file__).resolve().parents[1]
STAGE = SPACE / "stage.sh"
JUNK = re.compile(
    r"(^|/)(\.env[^/]*|\.venv|data|tests|__pycache__|\.pytest_cache|\.ruff_cache)(/|$)"
)


def stage(tmp_path: Path) -> Path:
    out = tmp_path / "stage"
    subprocess.run(["bash", str(STAGE), str(out)], check=True)
    return out


def test_stage_layout(tmp_path):
    out = stage(tmp_path)
    root = sorted(p.name for p in out.iterdir())
    assert root == [
        "README.md",
        "app.py",
        "backend",
        "overrides.txt",
        "packages.txt",
        "requirements.txt",
    ]
    assert sorted(p.name for p in (out / "backend").iterdir()) == ["app"]
    assert (out / "backend" / "app" / "main.py").is_file()


def test_stage_has_no_secrets_or_junk(tmp_path):
    out = stage(tmp_path)
    bad = [
        str(p.relative_to(out))
        for p in out.rglob("*")
        if JUNK.search(str(p.relative_to(out))) or p.suffix == ".pyc"
    ]
    assert bad == []


def test_stage_refuses_a_non_empty_folder(tmp_path):
    # An old upload left in place would be sent to the Space too; the script never deletes.
    out = tmp_path / "stage"
    out.mkdir()
    (out / "leftover.txt").write_text("old")
    result = subprocess.run(["bash", str(STAGE), str(out)], capture_output=True, text=True)
    assert result.returncode != 0
    assert "not empty" in result.stderr
    assert sorted(p.name for p in out.iterdir()) == ["leftover.txt"]


def test_readme_sdk_version_matches_the_locked_gradio():
    readme = (SPACE / "README.md").read_text()
    sdk = re.search(r"^sdk_version:\s*\"?([\d.]+)\"?\s*$", readme, re.M).group(1)
    locked = re.search(r"^gradio==([\d.]+)$", (SPACE / "requirements.txt").read_text(), re.M)
    assert sdk == locked.group(1)
    assert re.search(r'^python_version:\s*"3\.12"\s*$', readme, re.M)
    assert re.search(r"^app_file:\s*app\.py\s*$", readme, re.M)
