import math

import pytest

from app.ports import ChatMessage, TransientError, VectorRecord
from tests.fakes.embedder import HashEmbedder
from tests.fakes.llm import ScriptedLLM
from tests.fakes.vectors import InMemoryVectorIndex


def _cosine(a, b):
    return sum(x * y for x, y in zip(a, b, strict=True))


def test_hash_embedder_is_deterministic_and_unit_length():
    embedder = HashEmbedder()

    first, again = embedder.embed_query("retry transport"), embedder.embed_query("retry transport")

    assert first == again
    assert len(first) == embedder.dim
    assert math.isclose(sum(x * x for x in first), 1.0, rel_tol=1e-6)


def test_hash_embedder_shared_words_score_higher():
    embedder = HashEmbedder()
    query = embedder.embed_query("retry transport")
    near, far = embedder.embed_documents(["transport retry config", "vacation policy"])

    assert _cosine(query, near) > _cosine(query, far)


async def test_scripted_llm_replies_in_order_and_records():
    llm = ScriptedLLM(["one", "two"])
    messages = [ChatMessage("user", "hi")]

    assert await llm.complete(messages) == "one"
    assert await llm.complete(messages) == "two"
    assert llm.calls == [messages, messages]


async def test_scripted_llm_streams_its_reply():
    llm = ScriptedLLM(["streamed reply"])

    pieces = [piece async for piece in llm.stream([ChatMessage("user", "hi")])]

    assert "".join(pieces) == "streamed reply"


async def test_scripted_llm_reports_usage():
    llm = ScriptedLLM(["streamed reply"])
    usage: dict = {}
    messages = [ChatMessage("system", "a" * 40), ChatMessage("user", "b" * 20)]

    pieces = [piece async for piece in llm.stream(messages, usage=usage)]

    assert "".join(pieces) == "streamed reply"
    assert usage == {"in": 15, "out": len("streamed reply") // 4}


def test_in_memory_index_fails_next_upserts():
    index = InMemoryVectorIndex(fail_next_upserts=1)
    record = VectorRecord("a:1:0", [1.0, 0.0], {"document_id": "a", "version": 1, "ordinal": 0})

    with pytest.raises(TransientError):
        index.upsert("ns", [record])
    index.upsert("ns", [record])

    assert index.list_ids("ns", "a:") == ["a:1:0"]


def test_services_fixture_replaces_the_container(services):
    from app import container

    assert container.get_services() is services
    assert isinstance(services.vectors, InMemoryVectorIndex)
