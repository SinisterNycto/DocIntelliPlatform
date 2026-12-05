# Eval harness targets (see eval/README.md). Keys come from backend/.env and are never echoed.
VENV ?= $(CURDIR)/backend/.venv
LABEL ?= v1
# The free Gemini 2.5 Flash tier allows 20 requests a day, so the baseline answers and judges
# with Gemma 4 (30 req/min, 16K tokens/min, 14.4K req/day). Override on a key with real quota.
GEN_MODEL ?= gemma-4-26b-a4b-it
JUDGE_MODEL ?= gemma-4-26b-a4b-it
# Answer with another provider, e.g. a local Ollama model (see docker-compose.eval.yml).
GEN_PROVIDER ?= gemini
GEN_BASE_URL ?= http://localhost:11434/v1
GEN_TIMEOUT_S ?= 60
ARGS ?=
# feedback-export: the project id, an optional corpus name, and STACK=eval for the eval stack.
PROJECT ?=
CORPUS ?=
STACK ?= dev
PY := $(VENV)/bin/python
COMPOSE := BACKEND_PORT=8001 docker compose -p docintelli-eval -f docker-compose.yml -f docker-compose.eval.yml
WITH_ENV := set -a; . ../backend/.env; set +a;

.PHONY: space-lock space-stage space-push prod-up prod-down prod-config observe observe-down openapi feedback-export lab eval eval-up eval-down eval-fetch eval-setup eval-run eval-judge eval-report eval-spotcheck eval-agreement eval-teardown privacy-check

# Hugging Face Space (docs/deploy.md, section 2). space-lock re-resolves the Space's Python 3.12
# lock, seeded from the image's lock so shared packages keep their pins (uv from requirements-dev).
UV := backend/.venv/bin/uv
SPACE_LOCK := $(UV) pip compile requirements.in --python-version 3.12 --python-platform x86_64-manylinux_2_28 --index-strategy unsafe-best-match --emit-index-url -q -o requirements.txt

space-lock:
	test -f space/requirements.txt || cp backend/requirements.lock space/requirements.txt
	cd space && ../$(SPACE_LOCK)

# space-push stages a fresh temporary folder and uploads it to the Space; the upload replaces the
# Space's files (`hf auth login` first). space-stage only stages and prints where.
SPACE_REPO ?= swastiknegi/docintelli-v2

space-stage:
	out=$$(mktemp -d)/space && bash space/stage.sh $$out

space-push:
	out=$$(mktemp -d)/space && bash space/stage.sh $$out && \
	backend/.venv/bin/hf upload $(SPACE_REPO) $$out . --repo-type space --delete "*" \
	  --commit-message "deploy revamp $$(git rev-parse --short HEAD)"

# Production stack on one Docker host (docker-compose.prod.yml, docs/deploy.md): copy
# .env.prod.example to .env.prod and fill it in first. prod-down keeps the data volumes.
# prod-config only validates (the full config would print the secrets).
PROD_COMPOSE := docker compose -f docker-compose.prod.yml --env-file .env.prod

prod-up:
	$(PROD_COMPOSE) up -d --build

prod-down:
	$(PROD_COMPOSE) down

prod-config:
	$(PROD_COMPOSE) config --quiet && echo "docker-compose.prod.yml with .env.prod is valid"

# Traces and metrics (docs: README, "Observability"): the dev stack with telemetry on, plus Jaeger
# (http://localhost:16686) and Prometheus (http://localhost:9090), both bound to this machine only.
observe:
	OTEL_ENABLED=true docker compose --profile observability up -d --build

observe-down:
	docker compose --profile observability down

# Regenerate the committed API schema (backend/openapi.json); a test fails when it is stale.
openapi:
	cd backend && .venv/bin/python -m app.tools.dump_openapi > openapi.json

# Thumbs-down answers of one project as draft eval items (eval/README.md, "From feedback to eval
# items"). They can quote private documents, so they go to the gitignored eval/candidates/. The
# export is written beside the final name first, so a failed or empty run keeps an earlier file of
# the day (and leaves its .part file behind). PROJECT and STACK reach the shell as environment
# variables, so that they are checked before they are used in a command or a path.
feedback-export: export FEEDBACK_PROJECT = $(PROJECT)
feedback-export: export FEEDBACK_STACK = $(STACK)
feedback-export:
	@test -n "$$FEEDBACK_PROJECT" || { echo "usage: make feedback-export PROJECT=<id> [CORPUS=<name>] [STACK=eval]" >&2; exit 2; }
	@case "$$FEEDBACK_PROJECT" in *[!0-9a-fA-F]*) bad=1;; *) bad=;; esac; \
		test -z "$$bad" && test "$${#FEEDBACK_PROJECT}" -eq 24 || { echo "PROJECT must be a 24-character hex project id" >&2; exit 2; }
	@case "$$FEEDBACK_STACK" in dev|eval) ;; *) echo "STACK must be dev or eval" >&2; exit 2;; esac
	@mkdir -p eval/candidates
	@out="eval/candidates/$(PROJECT)-$$(date +%F).jsonl"; \
		$(if $(filter eval,$(STACK)),set -a; . backend/.env; set +a; $(COMPOSE),docker compose) exec -T backend \
		python -m app.tools.export_feedback --project "$(PROJECT)" $(if $(CORPUS),--corpus "$(CORPUS)") $(ARGS) \
		> "$$out.part" || { echo "the export failed; nothing was written" >&2; exit 1; }; \
		if [ -s "$$out.part" ]; then mv "$$out.part" "$$out" && echo "wrote $$out"; \
		else echo "no drafts to export; nothing was written"; fi

# Offline retrieval lab (eval/lab): screens configurations; the stack run is the committed truth.
SWEEP ?= baseline
lab:
	@cd eval && $(WITH_ENV) PYTHONPATH=../backend $(PY) -m lab sweep $(SWEEP) $(ARGS)

eval: eval-fetch eval-setup eval-run eval-judge eval-report

eval-up:
	@set -a; . backend/.env; set +a; EVAL_LLM_MODEL=$(GEN_MODEL) EVAL_LLM_PROVIDER=$(GEN_PROVIDER) EVAL_LLM_BASE_URL=$(GEN_BASE_URL) EVAL_LLM_TIMEOUT_S=$(GEN_TIMEOUT_S) $(COMPOSE) up -d --build mongodb redis backend celery_worker celery_beat

eval-down:
	@set -a; . backend/.env; set +a; $(COMPOSE) down

eval-fetch:
	@cd eval && $(PY) -m tools.fetch_corpora

eval-setup:
	@cd eval && $(WITH_ENV) $(PY) -m harness setup

eval-run:
	@cd eval && $(WITH_ENV) EVAL_LLM_MODEL=$(GEN_MODEL) $(PY) -m harness run --label $(LABEL) $(ARGS)

eval-judge:
	@cd eval && $(WITH_ENV) EVAL_JUDGE_MODEL=$(JUDGE_MODEL) $(PY) -m harness judge $(LABEL)

eval-report:
	@cd eval && $(PY) -m harness report $(LABEL)

eval-spotcheck:
	@cd eval && $(PY) -m harness spotcheck $(LABEL)

eval-agreement:
	@cd eval && $(PY) -m harness agreement $(LABEL)

eval-teardown:
	@cd eval && $(WITH_ENV) $(PY) -m harness teardown

# Pinecone must hold vectors and IDs only: checks every vector's metadata in the eval namespaces.
privacy-check:
	@cd eval && $(WITH_ENV) $(PY) -m tools.privacy_check --out results/$(LABEL)/privacy.json
