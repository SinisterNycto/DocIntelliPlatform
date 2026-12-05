"""The image's build context and the `make feedback-export` guard rails."""

import re
import subprocess
from datetime import date
from pathlib import Path

import pytest

BACKEND_DIR = Path(__file__).resolve().parent.parent
MAKEFILE = BACKEND_DIR.parent / "Makefile"
PROJECT = "0123456789abcdef01234567"


def test_secrets_and_local_files_stay_out_of_the_image():
    rules = (BACKEND_DIR / ".dockerignore").read_text().split()

    for pattern in (".env", ".env.*", ".venv", "__pycache__", ".pytest_cache", ".ruff_cache"):
        assert f"**/{pattern}" in rules
    assert rules.index("!.env.example") > rules.index("**/.env.*")
    assert "data/" in rules


def dockerfile_lines() -> list[str]:
    return [line.strip() for line in (BACKEND_DIR / "Dockerfile").read_text().splitlines()]


def test_base_image_names_a_patch_version():
    base = next(line for line in dockerfile_lines() if line.startswith("FROM "))

    assert re.fullmatch(r"FROM python:3\.13\.\d+-slim", base)


def test_xet_downloads_are_off_before_any_model_download():
    lines = dockerfile_lines()
    xet = lines.index("ENV HF_HUB_DISABLE_XET=1")
    downloads = [
        i for i, line in enumerate(lines) if "download" in line and not line.startswith("#")
    ]

    assert downloads
    assert xet < min(downloads)


def dockerfile_instructions() -> list[str]:
    """The Dockerfile's instructions, with backslash-continued lines joined."""
    joined = (BACKEND_DIR / "Dockerfile").read_text().replace("\\\n", " ")
    return [line.strip() for line in joined.splitlines() if line.strip()]


def test_model_downloads_are_retried():
    downloads = [i for i in dockerfile_instructions() if i.startswith("RUN") and "download" in i]

    assert downloads
    assert all("for attempt in" in run for run in downloads)


def test_image_installs_the_lock():
    installs = [line for line in dockerfile_lines() if "pip install" in line]

    assert installs
    assert all("-r requirements.lock" in line for line in installs)
    assert "COPY requirements.lock ." in dockerfile_lines()


def test_lock_pins_every_package():
    lines = (BACKEND_DIR / "requirements.lock").read_text().splitlines()
    requirements = [
        line.split("#")[0].strip()
        for line in lines
        if line.strip() and not line.lstrip().startswith(("#", "--"))
    ]

    options = [line for line in lines if line.startswith("-")]

    assert requirements
    assert all(re.fullmatch(r"[A-Za-z0-9._-]+(\[[a-z0-9,_-]+\])?==\S+", r) for r in requirements)
    # Only PyPI and the CPU-only torch index (D15); no other index, link or editable install.
    assert options == [
        "--index-url https://pypi.org/simple",
        "--extra-index-url https://download.pytorch.org/whl/cpu",
    ]


def export(tmp_path, *args, docker="echo '{\"id\": 1}'"):
    """Run the target in `tmp_path` with a stub `docker`: no stack and no real `.env`."""
    stub = tmp_path / "bin" / "docker"
    stub.parent.mkdir(exist_ok=True)
    stub.write_text(f"#!/bin/sh\ntouch '{tmp_path}/docker-called'\n{docker}\n")
    stub.chmod(0o755)
    (tmp_path / "backend").mkdir(exist_ok=True)
    (tmp_path / "backend" / ".env").write_text("")
    return subprocess.run(
        ["make", "-f", str(MAKEFILE), "feedback-export", *args],  # noqa: S607 (make, from PATH)
        cwd=tmp_path,
        env={"PATH": f"{stub.parent}:/usr/bin:/bin"},
        capture_output=True,
        text=True,
        timeout=60,
    )


def candidate(tmp_path) -> Path:
    return tmp_path / "eval" / "candidates" / f"{PROJECT}-{date.today().isoformat()}.jsonl"


@pytest.mark.parametrize(
    "args",
    [
        [],
        ["PROJECT=abc"],
        [f"PROJECT={PROJECT}0"],
        [f"PROJECT={PROJECT[:-1]}g"],
        ["PROJECT=../../../../tmp/x"],
        ["PROJECT=x'; touch injected; '"],
        [f"PROJECT={PROJECT}", "STACK=prod"],
        [f"PROJECT={PROJECT}", "STACK="],
        [f"PROJECT={PROJECT}", "STACK=dev eval"],
    ],
)
def test_export_refuses_bad_input(tmp_path, args):
    result = export(tmp_path, *args)

    assert result.returncode != 0
    assert "PROJECT" in result.stderr or "STACK" in result.stderr
    assert not (tmp_path / "docker-called").exists()
    assert not (tmp_path / "injected").exists()


@pytest.mark.parametrize("stack", ["dev", "eval"])
def test_export_writes_the_drafts(tmp_path, stack):
    result = export(tmp_path, f"PROJECT={PROJECT}", f"STACK={stack}")

    assert result.returncode == 0, result.stderr
    assert candidate(tmp_path).read_text() == '{"id": 1}\n'


@pytest.mark.parametrize(("docker", "ok"), [("true", True), ("exit 3", False)])
def test_empty_or_failed_export_keeps_the_earlier_file(tmp_path, docker, ok):
    assert export(tmp_path, f"PROJECT={PROJECT}").returncode == 0

    result = export(tmp_path, f"PROJECT={PROJECT}", docker=docker)

    assert (result.returncode == 0) is ok, result.stdout + result.stderr
    assert "nothing was written" in result.stdout + result.stderr
    assert candidate(tmp_path).read_text() == '{"id": 1}\n'


def licence_gate_args() -> list[str]:
    """The arguments of the pip-licenses call in the licence gate script."""
    script = (BACKEND_DIR / "scripts" / "check_licenses.sh").read_text().replace("\\\n", " ")
    calls = [line.split() for line in script.splitlines() if line.startswith("pip-licenses")]
    assert len(calls) == 1
    return calls[0]


def test_licence_gate_exempts_only_scipy():
    args = licence_gate_args()
    ignored = []
    for i, arg in enumerate(args):
        if arg.startswith(("--ignore-packages", "-i")):
            ignored += arg.split("=", 1)[1:]
            # The option takes several values: everything up to the next option or redirect.
            for value in args[i + 1 :]:
                if value.startswith(("-", ">")):
                    break
                ignored.append(value)

    assert ignored == ["scipy"]
    assert '--fail-on="GPL;Affero"' in args
    assert "--partial-match" in args
