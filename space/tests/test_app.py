import subprocess
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import app as space_app  # noqa: E402


def test_space_env_defaults():
    env = space_app.space_env({})
    assert env["UPLOAD_DIR"] == "/tmp/docintelli/uploads"
    assert env["DOCLING_ARTIFACTS_PATH"] == "/tmp/docintelli/docling-models"
    assert env["HF_HUB_DISABLE_XET"] == "1"
    assert env["REDIS_URL"] == "redis://localhost:6379/0"


def test_space_env_keeps_values_already_set():
    env = space_app.space_env({"UPLOAD_DIR": "/x", "GEMINI_API_KEY": "k"})
    assert env["UPLOAD_DIR"] == "/x"
    assert env["GEMINI_API_KEY"] == "k"


def test_child_commands():
    commands = dict(space_app.child_commands())
    assert list(dict(space_app.child_commands())) == ["redis", "worker", "beat", "api"]
    redis = commands["redis"]
    assert redis[0] == "redis-server"
    assert "--daemonize" not in redis
    assert redis[redis.index("--bind") + 1] == "127.0.0.1"
    assert redis[redis.index("--save") + 1] == ""
    assert redis[redis.index("--appendonly") + 1] == "no"
    worker = commands["worker"]
    assert worker[:4] == ["celery", "-A", "app.tasks", "worker"]
    assert worker[worker.index("-Q") + 1] == "ingest,maintenance"
    assert "--concurrency=1" in worker
    assert "--max-tasks-per-child=10" in worker
    beat = commands["beat"]
    assert beat[:4] == ["celery", "-A", "app.tasks", "beat"]
    assert beat[beat.index("--schedule") + 1] == "/tmp/celerybeat-schedule"
    assert commands["api"] == [
        "uvicorn",
        "app.main:app",
        "--host",
        "0.0.0.0",
        "--port",
        "7860",
    ]


def test_supervise_returns_first_exit_and_stops_the_rest():
    sleeper = subprocess.Popen([sys.executable, "-c", "import time; time.sleep(30)"])
    quitter = subprocess.Popen([sys.executable, "-c", "raise SystemExit(3)"])
    started = time.monotonic()
    code = space_app.supervise([("sleeper", sleeper), ("quitter", quitter)], poll_s=0.1)
    assert code == 3
    assert sleeper.poll() is not None
    assert time.monotonic() - started < 15


def test_supervise_maps_a_clean_exit_to_failure():
    # Any child ending means the app is broken; the Space must restart, so never exit 0.
    done = subprocess.Popen([sys.executable, "-c", "pass"])
    assert space_app.supervise([("done", done)], poll_s=0.1) == 1


def test_child_env_puts_the_overrides_folder_first():
    assert space_app.child_env({"PYTHONPATH": "/a"}, "/o")["PYTHONPATH"] == "/o:/a"
    assert space_app.child_env({}, "/o")["PYTHONPATH"] == "/o"


def test_install_overrides_runs_pip_into_the_folder(tmp_path, monkeypatch):
    calls = []
    monkeypatch.setattr(space_app.subprocess, "run", lambda argv, **kw: calls.append(argv))
    pins = tmp_path / "overrides.txt"
    pins.write_text("# c\nmcp==2.3.0\n")
    space_app.install_overrides(pins, tmp_path / "target")
    assert calls == [
        [sys.executable, "-m", "pip", "install", "--quiet", "--no-deps"]
        + ["--target", str(tmp_path / "target"), "-r", str(pins)]
    ]


def test_install_overrides_does_nothing_without_pins(tmp_path, monkeypatch):
    calls = []
    monkeypatch.setattr(space_app.subprocess, "run", lambda argv, **kw: calls.append(argv))
    pins = tmp_path / "overrides.txt"
    pins.write_text("# only a comment\n")
    space_app.install_overrides(pins, tmp_path / "target")
    assert calls == []
