from celery import Celery
from celery.signals import worker_process_init, worker_process_shutdown

from app.core.config import settings

celery_app = Celery(
    "docintelli_worker",
    broker=settings.REDIS_URL,
    backend=settings.REDIS_URL,
    include=["app.tasks.ingestion", "app.tasks.maintenance", "app.tasks.sources"],
)

celery_app.conf.update(
    task_serializer="json",
    accept_content=["json"],
    result_serializer="json",
    timezone="UTC",
    enable_utc=True,
    # A task is acknowledged only once it finishes, so a crashed worker's task is redelivered.
    # Ingestion is idempotent (deterministic chunk IDs), so running it twice is safe.
    task_acks_late=True,
    task_reject_on_worker_lost=True,
    worker_prefetch_multiplier=1,
    # Each pool child loads torch and the embedder in worker_process_init (about 5 s); billiard
    # kills a child that has not reported UP within this many seconds (default 4).
    worker_proc_alive_timeout=120,
    task_time_limit=settings.INGEST_TIME_LIMIT_S,
    task_soft_time_limit=settings.INGEST_TIME_LIMIT_S - 60,
    # Redis redelivers an unacked task after visibility_timeout (default 1 h); it must outlast
    # the task limit, or a long run gets a concurrent duplicate.
    broker_transport_options={"visibility_timeout": settings.INGEST_TIME_LIMIT_S + 600},
    result_backend_transport_options={"visibility_timeout": settings.INGEST_TIME_LIMIT_S + 600},
    task_routes={
        "app.tasks.ingestion.*": {"queue": "ingest"},
        "app.tasks.maintenance.*": {"queue": "maintenance"},
        # A sync run does network I/O and queues ingestion, so it shares the ingest workers;
        # the scheduler's claim loop and source deletion are light maintenance.
        "app.tasks.sources.sync_source": {"queue": "ingest"},
        "app.tasks.sources.*": {"queue": "maintenance"},
    },
    beat_schedule={
        "reconcile-hourly": {"task": "app.tasks.maintenance.reconcile", "schedule": 3600.0},
        "sync-due-sources": {
            "task": "app.tasks.sources.sync_due_sources",
            "schedule": float(settings.SYNC_DUE_INTERVAL_S),
        },
    },
)


@worker_process_init.connect
def _start_telemetry(**_):
    """Each pool process makes its own exporter threads, after the fork (a no-op unless
    OTEL_ENABLED). Processes are recycled every few tasks, so the flush on exit matters."""
    from app import telemetry
    from app.core.logs import quiet_http_loggers

    quiet_http_loggers()
    telemetry.configure("docintelli-worker")


@worker_process_init.connect
def _warm_up_models(**_):
    """Load the embedder in each pool process before its first task (the worker never reranks)."""
    if not settings.WARM_UP_MODELS:
        return
    from app import container

    container.get_services().embedder.embed_query("warm up")


@worker_process_shutdown.connect
def _stop_telemetry(**_):
    from app import telemetry

    telemetry.shutdown()
