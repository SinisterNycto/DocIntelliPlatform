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
    }
    assert "app.tasks.ingestion" in conf.include
    assert "app.tasks.maintenance" in conf.include
    assert conf.beat_schedule["reconcile-hourly"] == {
        "task": "app.tasks.maintenance.reconcile",
        "schedule": 3600.0,
    }


def test_ingestion_tasks_route_to_ingest_queue():
    from app.tasks import ingestion

    router = celery_app.amqp.router
    for task in (ingestion.ingest_document, ingestion.purge_document_version):
        assert router.route({}, task.name)["queue"].name == "ingest"
