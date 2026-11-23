def test_llm_defaults_to_local_ollama():
    from app.core.config import Settings

    defaults = Settings(_env_file=None)

    assert defaults.LLM_PROVIDER == "openai_compatible"
    assert defaults.LLM_BASE_URL == "http://localhost:11434/v1"
    assert defaults.LLM_MODEL == "llama3.1:8b"


def test_ingest_time_limit_defaults_to_15_minutes():
    from app.core.config import Settings

    assert Settings(_env_file=None).INGEST_TIME_LIMIT_S == 900


def test_stuck_threshold_must_outlast_the_task_limit():
    """Otherwise the reconciler re-enqueues documents that are still being ingested."""
    import pytest
    from pydantic import ValidationError

    from app.core.config import Settings

    with pytest.raises(ValidationError, match="INGEST_STUCK_MINUTES"):
        Settings(_env_file=None, INGEST_TIME_LIMIT_S=3600, INGEST_STUCK_MINUTES=30)


def test_celery_uses_the_configured_limits():
    from app.core.config import settings
    from app.tasks.celery_app import celery_app

    assert celery_app.conf.task_time_limit == settings.INGEST_TIME_LIMIT_S
    assert celery_app.conf.task_soft_time_limit == settings.INGEST_TIME_LIMIT_S - 60


def test_broker_does_not_redeliver_a_task_that_is_still_running():
    """With acks_late, Redis redelivers any task unacked after visibility_timeout (default 1 h)."""
    from app.tasks.celery_app import celery_app

    limit = celery_app.conf.task_time_limit
    assert celery_app.conf.broker_transport_options["visibility_timeout"] > limit
    assert celery_app.conf.result_backend_transport_options["visibility_timeout"] > limit


def test_hybrid_retrieval_requires_mongot():
    import pytest
    from pydantic import ValidationError

    from app.core.config import Settings

    with pytest.raises(ValidationError, match="MONGOT_ENABLED"):
        Settings(_env_file=None, RETRIEVAL_MODE="hybrid", MONGOT_ENABLED=False)
    assert Settings(_env_file=None, RETRIEVAL_MODE="hybrid", MONGOT_ENABLED=True)
    assert Settings(_env_file=None).RETRIEVAL_CANDIDATES == 40


def test_reranker_defaults_and_can_be_turned_off():
    from app.container import _build_reranker
    from app.core.config import Settings, settings

    defaults = Settings(_env_file=None)
    assert defaults.RERANKER_MODEL == "cross-encoder/ms-marco-MiniLM-L-6-v2"
    assert defaults.RERANK_CANDIDATES == 20
    assert Settings(_env_file=None, RERANKER_MODEL="").RERANKER_MODEL == ""
    assert _build_reranker().id == settings.RERANKER_MODEL


def test_condensation_defaults_to_the_llm_rewrite():
    from app.core.config import Settings

    assert Settings(_env_file=None).CONDENSE_STRATEGY == "llm"
