"""The image's build context, the `make feedback-export` guard rails and the production stack."""

import re
import subprocess
from datetime import date
from pathlib import Path

import pytest
import yaml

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


def test_hub_is_offline_once_the_models_are_baked_in():
    instructions = dockerfile_instructions()
    offline = instructions.index("ENV HF_HUB_OFFLINE=1")
    downloads = [
        i for i, line in enumerate(instructions) if line.startswith("RUN") and "download" in line
    ]

    assert downloads
    assert offline > max(downloads)


def test_ci_image_smoke_test_imports_the_api_and_the_worker():
    workflow = yaml.safe_load((BACKEND_DIR.parent / ".github" / "workflows" / "ci.yml").read_text())
    runs = [step.get("run", "") for job in workflow["jobs"].values() for step in job["steps"]]
    smoke = [run for run in runs if run.startswith("docker run")]

    assert len(smoke) == 1
    assert "import app.main" in smoke[0]
    assert "import app.tasks" in smoke[0]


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


# The production stack (docker-compose.prod.yml, ops/Caddyfile, .env.prod.example).
ROOT = BACKEND_DIR.parent
PROD_COMPOSE = ROOT / "docker-compose.prod.yml"
PROD_ENV_EXAMPLE = ROOT / ".env.prod.example"
CADDYFILE = ROOT / "ops" / "Caddyfile"
BACKEND_SERVICES = ("api", "worker", "beat")
SECRETS = (
    "GEMINI_API_KEY",
    "PINECONE_API_KEY",
    "CLERK_WEBHOOK_SECRET",
    "CLERK_SECRET_KEY",
)


def prod_services() -> dict:
    return yaml.safe_load(PROD_COMPOSE.read_text())["services"]


def env_example() -> dict[str, str]:
    """The example's KEY=value lines (comments and blank lines skipped)."""
    pairs = {}
    for line in PROD_ENV_EXAMPLE.read_text().splitlines():
        if line.strip() and not line.lstrip().startswith("#"):
            key, sep, value = line.partition("=")
            assert sep, f"not a KEY=value line: {line!r}"
            pairs[key.strip()] = value.strip()
    return pairs


def as_dict(environment) -> dict:
    """A service's `environment`, written as a mapping or as a list of KEY=value."""
    if isinstance(environment, list):
        return dict(item.split("=", 1) for item in environment)
    return environment or {}


def test_prod_stack_has_its_services_and_a_project_name():
    compose = yaml.safe_load(PROD_COMPOSE.read_text())
    services = compose["services"]

    assert set(services) == {"api", "worker", "beat", "redis", "mongodb", "caddy"}
    # Its own project, so it never collides with the dev or eval stacks on one machine.
    assert compose["name"] == "docintelli-prod"
    assert services["mongodb"]["profiles"] == ["bundled-db"]
    assert all("profiles" not in s for name, s in services.items() if name != "mongodb")
    assert all("container_name" not in s for s in services.values())


def test_only_caddy_publishes_ports():
    services = prod_services()

    assert {name for name, s in services.items() if s.get("ports")} == {"caddy"}
    assert sorted(str(port) for port in services["caddy"]["ports"]) == ["443:443", "80:80"]


def test_nothing_reloads_code():
    assert "--reload" not in PROD_COMPOSE.read_text()
    assert all(
        "volumes" not in s or "./backend:/app" not in s["volumes"] for s in prod_services().values()
    )


def test_worker_runs_one_process_by_default():
    command = prod_services()["worker"]["command"]

    assert "--concurrency=${WORKER_CONCURRENCY:-1}" in command
    assert "-Q ingest,maintenance" in command


def test_api_healthcheck_hits_the_health_route():
    test = prod_services()["api"]["healthcheck"]["test"]

    assert "http://localhost:8000/api/health" in " ".join(test)


def test_backend_services_share_the_env_file_and_retrieval_defaults_to_hybrid():
    services = prod_services()

    for name in BACKEND_SERVICES:
        environment = as_dict(services[name]["environment"])
        assert services[name]["env_file"] == ["${PROD_ENV_FILE:-.env.prod}"]
        assert environment["RETRIEVAL_MODE"] == "${RETRIEVAL_MODE:-hybrid}"
        # Deployment choices live in the env file, not in the compose file.
        assert "HOSTED_MODE" not in environment
        assert "MONGODB_URI" not in environment


def test_api_waits_for_the_bundled_database_only_when_it_runs():
    depends = prod_services()["api"]["depends_on"]

    assert depends["mongodb"] == {"condition": "service_healthy", "required": False}


def test_env_example_lists_every_compose_and_caddy_variable():
    referenced = set(re.findall(r"\$\{([A-Z_][A-Z0-9_]*)", PROD_COMPOSE.read_text()))
    referenced |= set(re.findall(r"\{\$([A-Z_][A-Z0-9_]*)\}", CADDYFILE.read_text()))
    example = env_example()

    assert referenced
    assert referenced <= set(example)
    # Caddy reads its variables from its own environment.
    caddy_env = as_dict(prod_services()["caddy"]["environment"])
    assert {"SITE_ADDRESS", "MAX_UPLOAD_MB"} <= set(caddy_env)


def test_env_example_has_no_secrets_and_hosted_defaults():
    example = env_example()

    assert all(example[name] == "" for name in SECRETS)
    for name in ("CLERK_ISSUER_URL", "CLERK_AUTHORIZED_PARTIES", "CORS_ORIGINS", "SITE_ADDRESS"):
        assert example[name] == ""
    assert example["PROD_ENV_FILE"] == ".env.prod"
    assert example["ENV"] == "production"
    assert example["HOSTED_MODE"] == "true"
    assert example["LLM_PROVIDER"] == "gemini"
    assert example["LLM_MODEL"] == "gemma-4-26b-a4b-it"
    assert example["MCP_ALLOWED_HOSTS"] == ""
    assert example["MONGODB_URI"] == "mongodb://mongodb:27017/?directConnection=true"
    assert "EVAL_AUTH_TOKEN" not in example


def test_env_example_uses_real_setting_names():
    from app.core.config import Settings

    compose_only = {"COMPOSE_PROFILES", "PROD_ENV_FILE", "SITE_ADDRESS", "WORKER_CONCURRENCY"}

    assert set(env_example()) - compose_only <= set(Settings.model_fields)


def test_real_prod_env_file_stays_out_of_git():
    rules = (ROOT / ".gitignore").read_text().split()

    assert ".env.prod" in rules


def caddy_lines() -> list[str]:
    return [line.strip() for line in CADDYFILE.read_text().splitlines()]


def test_caddy_serves_the_site_address_and_caps_bodies():
    lines = caddy_lines()

    assert "{$SITE_ADDRESS} {" in lines
    assert "max_size {$MAX_UPLOAD_MB}MiB" in lines
    assert lines[lines.index("max_size {$MAX_UPLOAD_MB}MiB") - 1] == "request_body {"


def test_caddy_streams_server_sent_events():
    lines = caddy_lines()

    assert "reverse_proxy api:8000 {" in lines
    assert "flush_interval -1" in lines
    # Compression would hold back streamed tokens until a buffer fills.
    assert not any(line.startswith("encode") for line in lines)


@pytest.mark.parametrize(
    ("target", "expected"),
    [("prod-up", "up -d --build"), ("prod-down", "down"), ("prod-config", "config --quiet")],
)
def test_prod_targets_use_the_prod_files(target, expected):
    result = subprocess.run(
        ["make", "-n", "-f", str(MAKEFILE), target],  # noqa: S607 (make, from PATH)
        capture_output=True,
        text=True,
        timeout=30,
    )

    assert result.returncode == 0, result.stderr
    command = result.stdout.splitlines()[0]
    assert command.startswith("docker compose -f docker-compose.prod.yml --env-file .env.prod ")
    assert expected in command
    # Volumes hold the data: only a deliberate `down -v` removes them.
    assert "-v" not in command.split()
