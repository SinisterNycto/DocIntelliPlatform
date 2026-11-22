"""Behaviour every VectorIndex must share. The in-memory fake always runs; the Pinecone
adapter runs only with `-m pinecone` against a real test index (see conftest)."""

import os
import time
import uuid

import pytest

from app.ports import VectorRecord
from tests.fakes.vectors import InMemoryVectorIndex

FRESHNESS_TIMEOUT_S = 30.0


def _pinecone_index():
    """A real index of dimension 384. conftest blanks PINECONE_API_KEY, so the key for these
    opt-in tests comes from PINECONE_TEST_API_KEY. Tests only touch throwaway namespaces."""
    from app.adapters.pinecone_index import PineconeIndex

    api_key, name = os.environ.get("PINECONE_TEST_API_KEY"), os.environ.get("PINECONE_TEST_INDEX")
    if not api_key or not name:
        pytest.skip(
            "set PINECONE_TEST_API_KEY and PINECONE_TEST_INDEX to run pinecone contract tests"
        )
    return PineconeIndex(api_key, name, 384, "aws", "us-east-1")


@pytest.fixture(params=["memory", pytest.param("pinecone", marks=pytest.mark.pinecone)])
def index(request):
    if request.param == "memory":
        return InMemoryVectorIndex()
    return _pinecone_index()


@pytest.fixture
def namespace(index):
    name = f"contract-{uuid.uuid4().hex[:12]}"
    yield name
    index.delete_namespace(name)


def eventually(check, timeout_s: float = FRESHNESS_TIMEOUT_S):
    """Poll `check` until it returns a truthy value (vector stores are eventually consistent)."""
    deadline = time.monotonic() + timeout_s
    while True:
        result = check()
        if result or time.monotonic() >= deadline:
            return result
        time.sleep(0.5)


def _unit(*values: float) -> list[float]:
    """A deterministic vector of the index dimension, mostly zeros."""
    return list(values) + [0.0] * (384 - len(values))


def _record(record_id: str, vector: list[float]) -> VectorRecord:
    document_id, version, ordinal = record_id.split(":")
    return VectorRecord(
        id=record_id,
        values=vector,
        metadata={"document_id": document_id, "version": int(version), "ordinal": int(ordinal)},
    )


def test_upsert_then_query_ranks_by_cosine(index, namespace):
    index.upsert(
        namespace,
        [
            _record("a:1:0", _unit(1, 0, 0)),
            _record("b:1:0", _unit(0, 1, 0)),
            _record("c:1:0", _unit(0.7, 0.7, 0)),
        ],
    )

    matches = eventually(lambda: index.query(namespace, _unit(0, 1, 0), top_k=3))

    assert [m.id for m in matches][:2] == ["b:1:0", "c:1:0"]
    assert matches[0].score == pytest.approx(1.0, abs=1e-3)
    assert matches[0].metadata == {"document_id": "b", "version": 1, "ordinal": 0}


def test_upsert_same_id_overwrites(index, namespace):
    index.upsert(namespace, [_record("d:1:0", _unit(1, 0))])
    index.upsert(namespace, [_record("d:1:0", _unit(0, 1))])

    def overwritten():
        matches = index.query(namespace, _unit(0, 1), top_k=5)
        return matches if matches and matches[0].score > 0.99 else None

    matches = eventually(overwritten)

    assert [m.id for m in matches] == ["d:1:0"]


def test_query_missing_namespace_is_empty(index):
    assert index.query(f"missing-{uuid.uuid4().hex}", _unit(1), top_k=3) == []


def test_list_ids_by_prefix(index, namespace):
    ids = ["a:1:0", "a:1:1", "a:1:2", "a:2:0", "b:1:0"]
    index.upsert(namespace, [_record(i, _unit(1, n)) for n, i in enumerate(ids)])

    listed = eventually(lambda: sorted(index.list_ids(namespace, "a:1:")) or None)

    assert listed == ["a:1:0", "a:1:1", "a:1:2"]


def test_delete_ids(index, namespace):
    index.upsert(namespace, [_record("a:1:0", _unit(1)), _record("a:1:1", _unit(1, 1))])
    eventually(lambda: len(index.list_ids(namespace, "a:")) == 2)

    index.delete_ids(namespace, ["a:1:0"])

    assert eventually(lambda: index.list_ids(namespace, "a:") == ["a:1:1"])


def test_delete_namespace_twice_is_fine(index):
    name = f"contract-{uuid.uuid4().hex[:12]}"
    index.upsert(name, [_record("a:1:0", _unit(1))])
    eventually(lambda: index.list_ids(name, "a:"))

    index.delete_namespace(name)
    index.delete_namespace(name)
    index.delete_namespace(f"never-{uuid.uuid4().hex}")

    assert eventually(lambda: index.list_ids(name, "a:") == [])


def test_namespaces_are_isolated(index, namespace):
    other = f"contract-{uuid.uuid4().hex[:12]}"
    try:
        index.upsert(namespace, [_record("a:1:0", _unit(1))])
        index.upsert(other, [_record("b:1:0", _unit(1))])

        listed = eventually(lambda: index.list_ids(namespace, "") or None)

        assert listed == ["a:1:0"]
        assert namespace in eventually(lambda: index.list_namespaces())
    finally:
        index.delete_namespace(other)
