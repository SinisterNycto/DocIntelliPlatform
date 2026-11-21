import subprocess
import sys
from pathlib import Path

BACKEND_DIR = Path(__file__).resolve().parent.parent


async def test_root_ok(client):
    response = await client.get("/")
    assert response.status_code == 200


def test_import_does_not_load_models(test_env):
    code = (
        "import sys, app.main; "
        "assert 'sentence_transformers' not in sys.modules, 'sentence_transformers loaded'; "
        "assert 'torch' not in sys.modules, 'torch loaded'"
    )
    result = subprocess.run(
        [sys.executable, "-c", code],
        cwd=BACKEND_DIR,
        env={**test_env, "PATH": "/usr/bin:/bin"},
        capture_output=True,
        text=True,
        timeout=120,
    )
    assert result.returncode == 0, result.stderr[-2000:]
