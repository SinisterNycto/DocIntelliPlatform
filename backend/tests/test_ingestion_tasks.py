from unittest.mock import MagicMock

from app.tasks import ingestion


def test_website_task_rechecks_url_before_fetching(monkeypatch):
    statuses = []
    monkeypatch.setattr(ingestion, "update_doc_status", lambda *a: statuses.append(a))
    fetch = MagicMock()
    monkeypatch.setattr(ingestion.requests, "get", fetch)

    ingestion.process_website_task.run("doc1", "proj1", "http://127.0.0.1:6379/")

    fetch.assert_not_called()
    assert statuses[-1][:2] == ("doc1", "failed")
