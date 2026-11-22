from types import SimpleNamespace

import pinecone
import pytest

from app.adapters.pinecone_index import PineconeIndex, index_name_for
from app.ports import TransientError, VectorRecord
from tests.fakes.embedder import HashEmbedder


class FakeHandle:
    def __init__(self, error: Exception | None = None, fail_times: int | None = None):
        """Raise `error` on every call, or only on the first `fail_times` calls."""
        self.upserts: list[list[dict]] = []
        self.calls = 0
        self.error = error
        self.fail_times = fail_times

    def upsert(self, *, vectors, namespace, show_progress=True):
        self.calls += 1
        if self.error and (self.fail_times is None or self.calls <= self.fail_times):
            raise self.error
        self.upserts.append(list(vectors))


class FakeClient:
    """Stands in for `pinecone.Pinecone`: index existence, creation and handles."""

    def __init__(
        self, exists: bool = True, error: Exception | None = None, fail_times: int | None = None
    ):
        self.exists = exists
        self.created: list[dict] = []
        self.handle = FakeHandle(error, fail_times)

    def has_index(self, name):
        return self.exists

    def create_index(self, name, spec, dimension, metric):
        self.created.append({"name": name, "spec": spec, "dimension": dimension, "metric": metric})
        self.exists = True

    def Index(self, name):  # noqa: N802 - mirrors the SDK's method name
        return self.handle


def _index(client, sleeps: list | None = None) -> PineconeIndex:
    record = sleeps.append if sleeps is not None else (lambda s: None)
    return PineconeIndex(
        "key", "docintelli-test-hash", 16, "aws", "us-east-1", client=client, sleep=record
    )


def _records(n: int, **extra) -> list[VectorRecord]:
    return [
        VectorRecord(
            f"d:1:{i}", [0.1] * 16, {"document_id": "d", "version": 1, "ordinal": i, **extra}
        )
        for i in range(n)
    ]


def test_index_name_for():
    embedder = SimpleNamespace(slug="minilm-l6")

    assert index_name_for("docintelli-eval", embedder) == "docintelli-eval-minilm-l6"
    assert index_name_for("docintelli-dev", HashEmbedder()) == "docintelli-dev-hash"


def test_upsert_rejects_text_metadata():
    client = FakeClient()

    with pytest.raises(ValueError, match="text"):
        _index(client).upsert("ns", _records(1, text="secret chunk text"))

    assert client.handle.upserts == []


def test_upsert_batches_of_20():
    """Small requests: on a slow uplink a 100-vector request (~0.8 MB) outlives the read timeout."""
    client = FakeClient()

    _index(client).upsert("ns", _records(50))

    assert [len(batch) for batch in client.handle.upserts] == [20, 20, 10]
    assert client.handle.upserts[0][0] == {
        "id": "d:1:0",
        "values": [0.1] * 16,
        "metadata": {"document_id": "d", "version": 1, "ordinal": 0},
    }


def test_transient_batch_failure_is_retried_in_place():
    client = FakeClient(error=pinecone.ServiceError("unavailable", 503), fail_times=2)
    sleeps = []

    _index(client, sleeps).upsert("ns", _records(30))

    assert [len(batch) for batch in client.handle.upserts] == [20, 10]
    assert sleeps == [2, 4]


def test_batch_gives_up_after_three_attempts():
    client = FakeClient(error=pinecone.ServiceError("unavailable", 503))
    sleeps = []

    with pytest.raises(TransientError):
        _index(client, sleeps).upsert("ns", _records(1))

    assert client.handle.calls == 3
    assert sleeps == [2, 4]


def test_client_errors_are_not_retried():
    client = FakeClient(error=pinecone.ApiError("bad request", 400))

    with pytest.raises(pinecone.ApiError):
        _index(client).upsert("ns", _records(1))

    assert client.handle.calls == 1


def test_creates_missing_index_once():
    client = FakeClient(exists=False)
    index = _index(client)

    index.upsert("ns", _records(1))
    index.upsert("ns", _records(1))

    assert len(client.created) == 1
    created = client.created[0]
    assert (created["name"], created["dimension"], created["metric"]) == (
        "docintelli-test-hash",
        16,
        "cosine",
    )
    assert (created["spec"].cloud, created["spec"].region) == ("aws", "us-east-1")


def test_query_on_missing_index_is_empty():
    assert _index(FakeClient(exists=False)).query("ns", [0.1] * 16, top_k=3) == []


@pytest.mark.parametrize(
    "error",
    [
        pinecone.RateLimitError("slow down", 429),
        pinecone.ServiceError("unavailable", 503),
        pinecone.ApiError("gateway", 502),
        pinecone.PineconeConnectionError("reset"),
    ],
)
def test_rate_limits_and_outages_become_transient(error):
    with pytest.raises(TransientError):
        _index(FakeClient(error=error)).upsert("ns", _records(1))


def test_client_errors_propagate():
    error = pinecone.ApiError("bad request", 400)

    with pytest.raises(pinecone.ApiError):
        _index(FakeClient(error=error)).upsert("ns", _records(1))


def test_container_requires_pinecone_key(monkeypatch):
    from app import container
    from app.core.config import settings

    monkeypatch.setattr(settings, "PINECONE_API_KEY", "")

    with pytest.raises(RuntimeError, match="PINECONE_API_KEY"):
        container._build_vectors(HashEmbedder())


def test_container_names_index_after_embedder(monkeypatch):
    from app import container
    from app.core.config import settings

    monkeypatch.setattr(settings, "PINECONE_API_KEY", "pc-test-key")
    monkeypatch.setattr(settings, "PINECONE_INDEX_PREFIX", "docintelli-eval")

    assert container._build_vectors(HashEmbedder()).index_name == "docintelli-eval-hash"


def test_upsert_survives_losing_the_index_creation_race():
    """Two workers see no index; one creates it first, so the other's create gets a 409."""

    class RacedClient(FakeClient):
        def create_index(self, name, spec, dimension, metric):
            self.exists = True  # the other worker created it just before us
            raise pinecone.ConflictError("index already exists")

    client = RacedClient(exists=False)

    _index(client).upsert("ns", _records(2))

    assert len(client.handle.upserts[0]) == 2
