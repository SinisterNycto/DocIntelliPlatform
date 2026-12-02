"""HTTP client libraries log every request URL at INFO: Clerk user ids and fetched page URLs."""

import logging

import pytest

from app.main import create_app

HTTP_LOGGERS = ("httpx", "httpcore", "httpx2")


@pytest.fixture
def chatty_loggers():
    """Reset the loggers to INFO and restore them after the test."""
    saved = {name: logging.getLogger(name).level for name in HTTP_LOGGERS}
    for name in HTTP_LOGGERS:
        logging.getLogger(name).setLevel(logging.INFO)
    yield
    for name, level in saved.items():
        logging.getLogger(name).setLevel(level)


def test_building_the_api_quiets_the_http_client_loggers(chatty_loggers):
    create_app()

    for name in HTTP_LOGGERS:
        assert logging.getLogger(name).level == logging.WARNING


def test_worker_processes_quiet_the_http_client_loggers_on_init(chatty_loggers):
    from celery.signals import worker_process_init

    import app.tasks.celery_app  # noqa: F401  (connects the handlers)

    worker_process_init.send(sender=None)

    for name in HTTP_LOGGERS:
        assert logging.getLogger(name).level == logging.WARNING


def test_an_info_request_line_is_not_emitted_after_quieting(chatty_loggers, caplog):
    from app.core.logs import quiet_http_loggers

    quiet_http_loggers()
    with caplog.at_level(logging.INFO):
        logging.getLogger("httpx").info("GET https://api.clerk.com/v1/x?user_id=user_1")

    assert caplog.records == []
