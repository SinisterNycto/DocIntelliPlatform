from app.tasks.celery_app import celery_app


def test_celery_config():
    conf = celery_app.conf

    assert conf.task_acks_late is True
    assert conf.task_reject_on_worker_lost is True
    assert conf.worker_prefetch_multiplier == 1
    assert (conf.task_time_limit, conf.task_soft_time_limit) == (900, 840)
    assert conf.task_routes == {
        "app.tasks.ingestion.*": {"queue": "ingest"},
        "app.tasks.maintenance.*": {"queue": "maintenance"},
        "app.tasks.sources.sync_source": {"queue": "ingest"},
        "app.tasks.sources.*": {"queue": "maintenance"},
    }
    assert "app.tasks.ingestion" in conf.include
    assert "app.tasks.maintenance" in conf.include
    assert "app.tasks.sources" in conf.include
    assert conf.beat_schedule["reconcile-hourly"] == {
        "task": "app.tasks.maintenance.reconcile",
        "schedule": 3600.0,
    }


def test_ingestion_tasks_route_to_ingest_queue():
    from app.tasks import ingestion

    router = celery_app.amqp.router
    for task in (ingestion.ingest_document, ingestion.purge_document_version):
        assert router.route({}, task.name)["queue"].name == "ingest"


def test_beat_schedule_has_sync_due():
    from app.core.config import settings

    assert celery_app.conf.beat_schedule["sync-due-sources"] == {
        "task": "app.tasks.sources.sync_due_sources",
        "schedule": float(settings.SYNC_DUE_INTERVAL_S),
    }


def test_source_tasks_route_to_their_queues():
    from app.tasks import sources

    router = celery_app.amqp.router
    assert router.route({}, sources.sync_source.name)["queue"].name == "ingest"
    for task in (sources.sync_due_sources, sources.delete_source_documents):
        assert router.route({}, task.name)["queue"].name == "maintenance"


def test_pool_children_get_time_to_load_models_at_start_up():
    # Each child loads torch and the embedder in worker_process_init (about 5 s); billiard's
    # default 4 s wait for the child's UP message would SIGKILL it mid-load.
    assert celery_app.conf.worker_proc_alive_timeout == 120
