"""Hugging Face Space launcher for the DocIntelli backend (docs/deploy.md, section 2).

Free accounts only get ZeroGPU Gradio Spaces, so this one process stands in for the production
compose file: it starts Redis, the Celery worker and beat, a placeholder Gradio app with a
`@spaces.GPU` function (the ZeroGPU supervisor expects one; nothing here uses a GPU), and the API
on port 7860. If any child exits, the launcher stops the rest and exits non-zero so the Space
restarts instead of serving a half-dead app.

Settings come from the Space's secrets; `space_env` only fills in what a Space needs to differ
from the image defaults (writable paths on local disk, the local Redis).
"""

import os
import shutil
import signal
import subprocess
import sys
import time
from collections.abc import Mapping
from pathlib import Path

ROOT = Path(__file__).resolve().parent
BACKEND = ROOT / "backend"
API_PORT = 7860
OVERRIDES_FILE = ROOT / "overrides.txt"
OVERRIDES_DIR = "/tmp/docintelli/overrides"

SPACE_DEFAULTS = {
    # A free Space has no /data; local disk is writable but lost on restart. Uploads are only
    # needed until their ingestion ends.
    "UPLOAD_DIR": "/tmp/docintelli/uploads",
    "DOCLING_ARTIFACTS_PATH": "/tmp/docintelli/docling-models",
    # Xet downloads have stalled on slow links; plain HTTP resumes.
    "HF_HUB_DISABLE_XET": "1",
    "REDIS_URL": "redis://localhost:6379/0",
}


def space_env(environ: Mapping[str, str]) -> dict[str, str]:
    """The environment for the children: the Space defaults, overridden by anything already set."""
    return {**SPACE_DEFAULTS, **environ}


def child_env(env: Mapping[str, str], overrides_dir: str) -> dict[str, str]:
    """The backend processes' environment: `overrides_dir` first on the import path."""
    existing = env.get("PYTHONPATH")
    return {**env, "PYTHONPATH": f"{overrides_dir}:{existing}" if existing else overrides_dir}


def install_overrides(requirements: Path, target: Path) -> None:
    """Install the backend's own pins of the packages Gradio forces to other versions (mcp 2.x,
    a newer pydantic; see space/lock.sh) into `target`. Only the backend processes put `target` on
    their import path, so the launcher and Gradio keep the versions the Space builder chose."""
    pins = [
        line
        for line in requirements.read_text(encoding="utf-8").splitlines()
        if line.strip() and not line.lstrip().startswith("#")
    ]
    if not pins:
        return
    subprocess.run(  # noqa: S603
        [sys.executable, "-m", "pip", "install", "--quiet", "--no-deps"]
        + ["--target", str(target), "-r", str(requirements)],
        check=True,
    )


def child_commands() -> list[tuple[str, list[str]]]:
    """Name and argv of each long-running child, in start order. All run from `backend/`."""
    return [
        (
            "redis",
            ["redis-server", "--bind", "127.0.0.1", "--port", "6379"]
            + ["--save", "", "--appendonly", "no"],
        ),
        (
            "worker",
            ["celery", "-A", "app.tasks", "worker", "-Q", "ingest,maintenance"]
            + ["--loglevel=info", "--concurrency=1", "--max-tasks-per-child=10"],
        ),
        (
            "beat",
            ["celery", "-A", "app.tasks", "beat", "--loglevel=info"]
            + ["--schedule", "/tmp/celerybeat-schedule"],
        ),
        (
            "api",
            ["uvicorn", "app.main:app", "--host", "0.0.0.0", "--port", str(API_PORT)],  # noqa: S104
        ),
    ]


def _stop(procs: list[tuple[str, subprocess.Popen]], grace_s: float = 10.0) -> None:
    for _, proc in procs:
        if proc.poll() is None:
            proc.terminate()
    deadline = time.monotonic() + grace_s
    for _, proc in procs:
        try:
            proc.wait(timeout=max(0.0, deadline - time.monotonic()))
        except subprocess.TimeoutExpired:
            proc.kill()
            proc.wait()


def supervise(procs: list[tuple[str, subprocess.Popen]], poll_s: float = 2.0) -> int:
    """Wait until any child exits, stop the others, and return a non-zero exit code."""
    while True:
        for name, proc in procs:
            code = proc.poll()
            if code is not None:
                print(f"[space] {name} exited with code {code}; stopping the rest", flush=True)
                _stop(procs)
                return code or 1
        time.sleep(poll_s)


def _download_docling_models(target: str) -> None:
    if Path(target).is_dir() and any(Path(target).iterdir()):
        return
    for attempt in range(1, 4):
        print(f"[space] downloading docling models (attempt {attempt})", flush=True)
        result = subprocess.run(  # noqa: S603
            ["docling-tools", "models", "download", "layout", "tableformer", "-o", target],  # noqa: S607
            check=False,
        )
        if result.returncode == 0:
            return
        shutil.rmtree(target, ignore_errors=True)
        time.sleep(5)
    raise SystemExit("[space] docling models could not be downloaded")


def _wait_for_redis(timeout_s: float = 30.0) -> None:
    deadline = time.monotonic() + timeout_s
    while time.monotonic() < deadline:
        ping = subprocess.run(["redis-cli", "ping"], capture_output=True, text=True, check=False)  # noqa: S607
        if ping.stdout.strip() == "PONG":
            return
        time.sleep(0.5)
    raise SystemExit("[space] redis did not start")


def _start_placeholder_gradio() -> None:
    import gradio as gr
    import spaces

    @spaces.GPU
    def placeholder(text: str) -> str:
        return text

    demo = gr.Interface(fn=placeholder, inputs="text", outputs="text")
    demo.launch(server_name="127.0.0.1", server_port=7861, prevent_thread_lock=True)


def main() -> None:
    env = space_env(os.environ)
    os.environ.update(env)
    Path(env["UPLOAD_DIR"]).mkdir(parents=True, exist_ok=True)
    _download_docling_models(env["DOCLING_ARTIFACTS_PATH"])
    print("[space] installing the backend's own pydantic and mcp", flush=True)
    install_overrides(OVERRIDES_FILE, Path(OVERRIDES_DIR))
    backend_env = child_env(env, OVERRIDES_DIR)

    procs: list[tuple[str, subprocess.Popen]] = []

    def on_signal(signum, _frame):
        _stop(procs)
        sys.exit(128 + signum)

    signal.signal(signal.SIGTERM, on_signal)

    commands = child_commands()
    for name, argv in commands:
        if name == "api":
            # The placeholder must exist before the API takes port 7860.
            print("[space] starting the placeholder gradio app", flush=True)
            _start_placeholder_gradio()
        print(f"[space] starting {name}", flush=True)
        procs.append((name, subprocess.Popen(argv, cwd=BACKEND, env=backend_env)))  # noqa: S603
        if name == "redis":
            _wait_for_redis()

    sys.exit(supervise(procs))


if __name__ == "__main__":
    main()
