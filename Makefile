# Eval harness targets (see eval/README.md). Keys come from backend/.env and are never echoed.
VENV ?= /Users/swastiknegi/DocIntelliPlatform/backend/.venv
LABEL ?= v1
ARGS ?=
PY := $(VENV)/bin/python
COMPOSE := BACKEND_PORT=8001 docker compose -f docker-compose.yml -f docker-compose.eval.yml
WITH_ENV := set -a; . ../backend/.env; set +a;

.PHONY: eval eval-up eval-down eval-index eval-fetch eval-setup eval-run eval-judge eval-report eval-spotcheck eval-agreement eval-teardown

eval: eval-fetch eval-setup eval-run eval-judge eval-report

eval-up:
	@set -a; . backend/.env; set +a; $(COMPOSE) up -d --build mongodb redis backend celery_worker

eval-down:
	@set -a; . backend/.env; set +a; $(COMPOSE) down

eval-index:
	@cd eval && $(WITH_ENV) $(PY) -m tools.create_index

eval-fetch:
	@cd eval && $(PY) -m tools.fetch_corpora

eval-setup:
	@cd eval && $(WITH_ENV) $(PY) -m harness setup

eval-run:
	@cd eval && $(WITH_ENV) $(PY) -m harness run --label $(LABEL) $(ARGS)

eval-judge:
	@cd eval && $(WITH_ENV) $(PY) -m harness judge $(LABEL)

eval-report:
	@cd eval && $(PY) -m harness report $(LABEL)

eval-spotcheck:
	@cd eval && $(PY) -m harness spotcheck $(LABEL)

eval-agreement:
	@cd eval && $(PY) -m harness agreement $(LABEL)

eval-teardown:
	@cd eval && $(WITH_ENV) $(PY) -m harness teardown
