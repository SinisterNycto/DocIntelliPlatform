import json
from types import SimpleNamespace

import httpx
import pytest
from langchain_core.language_models import BaseChatModel
from langchain_core.language_models.fake_chat_models import GenericFakeChatModel
from langchain_core.messages import AIMessage, AIMessageChunk, HumanMessage, SystemMessage
from langchain_core.outputs import ChatGenerationChunk

from app.adapters.llm import (
    GeminiProvider,
    OpenAICompatibleProvider,
    build_llm,
    is_provider_busy,
)
from app.ports import ChatMessage, TransientError

MESSAGES = [
    ChatMessage("system", "Answer from the documents."),
    ChatMessage("user", "How do retries work?"),
    ChatMessage("assistant", "Earlier answer."),
]


def _completion(content: str) -> dict:
    return {
        "id": "c1",
        "object": "chat.completion",
        "created": 0,
        "model": "llama3.1:8b",
        "choices": [
            {
                "index": 0,
                "message": {"role": "assistant", "content": content},
                "finish_reason": "stop",
            }
        ],
    }


def _sse(*deltas: str, usage: dict | None = None) -> bytes:
    lines = []
    for delta in deltas:
        chunk = {
            "id": "c1",
            "object": "chat.completion.chunk",
            "created": 0,
            "model": "llama3.1:8b",
            "choices": [{"index": 0, "delta": {"content": delta}, "finish_reason": None}],
        }
        lines.append(f"data: {json.dumps(chunk)}\n\n")
    if usage:  # OpenAI sends the totals in a last chunk with no choices
        final = {
            "id": "c1",
            "object": "chat.completion.chunk",
            "created": 0,
            "model": "llama3.1:8b",
            "choices": [],
            "usage": usage,
        }
        lines.append(f"data: {json.dumps(final)}\n\n")
    lines.append("data: [DONE]\n\n")
    return "".join(lines).encode()


def _openai(handler) -> OpenAICompatibleProvider:
    client = httpx.AsyncClient(transport=httpx.MockTransport(handler))
    return OpenAICompatibleProvider(
        "http://ollama.test/v1", "", "llama3.1:8b", timeout_s=5, http_async_client=client
    )


async def test_openai_complete_sends_messages():
    seen = {}

    def handler(request: httpx.Request) -> httpx.Response:
        seen["url"] = str(request.url)
        seen["body"] = json.loads(request.content)
        seen["auth"] = request.headers.get("authorization")
        return httpx.Response(200, json=_completion("Use a transport."))

    reply = await _openai(handler).complete(MESSAGES, max_tokens=64, temperature=0.1)

    assert reply == "Use a transport."
    assert seen["url"] == "http://ollama.test/v1/chat/completions"
    assert seen["auth"] == "Bearer unused"  # Ollama ignores the key, the client needs one
    body = seen["body"]
    assert body["model"] == "llama3.1:8b"
    assert [(m["role"], m["content"]) for m in body["messages"]] == [
        ("system", "Answer from the documents."),
        ("user", "How do retries work?"),
        ("assistant", "Earlier answer."),
    ]
    assert body["max_completion_tokens"] == 64
    assert body["temperature"] == 0.1


async def test_openai_stream_yields_deltas():
    def handler(request: httpx.Request) -> httpx.Response:
        assert json.loads(request.content)["stream"] is True
        headers = {"content-type": "text/event-stream"}
        return httpx.Response(200, content=_sse("Hel", "lo", "!"), headers=headers)

    pieces = [p async for p in _openai(handler).stream(MESSAGES)]

    assert [p for p in pieces if p] == ["Hel", "lo", "!"]


async def test_openai_stream_reports_usage():
    seen = {}
    usage = {"prompt_tokens": 42, "completion_tokens": 7, "total_tokens": 49}

    def handler(request: httpx.Request) -> httpx.Response:
        seen["body"] = json.loads(request.content)
        headers = {"content-type": "text/event-stream"}
        return httpx.Response(200, content=_sse("Hel", "lo", usage=usage), headers=headers)

    reported: dict = {}
    pieces = [p async for p in _openai(handler).stream(MESSAGES, usage=reported)]

    assert "".join(pieces) == "Hello"
    assert seen["body"]["stream_options"] == {"include_usage": True}
    assert reported == {"in": 42, "out": 7}


async def test_stream_without_usage_leaves_dict_empty():
    def handler(request: httpx.Request) -> httpx.Response:
        headers = {"content-type": "text/event-stream"}
        return httpx.Response(200, content=_sse("Hel", "lo"), headers=headers)

    reported: dict = {}
    pieces = [p async for p in _openai(handler).stream(MESSAGES, usage=reported)]

    assert "".join(pieces) == "Hello"
    assert reported == {}


class _UsageChatModel(BaseChatModel):
    """Streams two chunks that each carry a usage delta, as langchain-google-genai does."""

    @property
    def _llm_type(self) -> str:
        return "usage-fake"

    def _generate(self, *args, **kwargs):
        raise NotImplementedError

    async def _astream(self, *args, **kwargs):
        first = {"input_tokens": 8, "output_tokens": 2, "total_tokens": 10}
        second = {"input_tokens": 3, "output_tokens": 1, "total_tokens": 4}
        yield ChatGenerationChunk(message=AIMessageChunk(content="po", usage_metadata=first))
        yield ChatGenerationChunk(message=AIMessageChunk(content="ng", usage_metadata=second))


async def test_gemini_stream_sums_usage_deltas():
    provider = GeminiProvider(
        "key", "gemma-4-26b-a4b-it", timeout_s=5, chat_model=_UsageChatModel()
    )

    reported: dict = {}
    pieces = [p async for p in provider.stream(MESSAGES, usage=reported)]

    assert "".join(pieces) == "pong"
    assert reported == {"in": 11, "out": 3}


class _NegativeCorrectionChatModel(_UsageChatModel):
    """The last chunk corrects the input count downwards, past zero."""

    async def _astream(self, *args, **kwargs):
        first = {"input_tokens": 2, "output_tokens": 2, "total_tokens": 4}
        fix = {"input_tokens": -5, "output_tokens": 1, "total_tokens": -4}
        yield ChatGenerationChunk(message=AIMessageChunk(content="po", usage_metadata=first))
        yield ChatGenerationChunk(message=AIMessageChunk(content="ng", usage_metadata=fix))


async def test_stream_usage_never_goes_negative():
    provider = GeminiProvider(
        "key", "gemma-4-26b-a4b-it", timeout_s=5, chat_model=_NegativeCorrectionChatModel()
    )

    reported: dict = {}
    [p async for p in provider.stream(MESSAGES, usage=reported)]

    assert reported == {"in": 0, "out": 3}


@pytest.mark.parametrize("status", [429, 503])
async def test_openai_overload_is_transient(status):
    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(status, json={"error": {"message": "busy"}})

    with pytest.raises(TransientError):
        await _openai(handler).complete(MESSAGES)


class _StatusError(Exception):
    def __init__(self, status_code=None, code=None):
        super().__init__("provider error")
        self.status_code = status_code
        self.code = code


@pytest.mark.parametrize(
    "exc",
    [_StatusError(status_code=429), _StatusError(status_code=503), _StatusError(code=429)],
    ids=["429", "503", "code-429"],
)
def test_rate_limit_and_unavailable_are_busy(exc):
    assert is_provider_busy(exc)


def test_busy_cause_is_found_through_wrappers():
    try:
        try:
            raise _StatusError(status_code=503)
        except _StatusError as cause:
            raise TransientError("wrapped") from cause
    except TransientError as wrapped:
        assert is_provider_busy(wrapped)


@pytest.mark.parametrize(
    "exc",
    [_StatusError(status_code=500), _StatusError(status_code=400), RuntimeError("boom")],
    ids=["500", "400", "plain"],
)
def test_other_failures_are_not_busy(exc):
    assert not is_provider_busy(exc)


async def test_openai_unavailable_stream_is_busy():
    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(503, json={"error": {"message": "busy"}})

    with pytest.raises(TransientError) as raised:
        async for _ in _openai(handler).stream(MESSAGES):
            pass
    assert is_provider_busy(raised.value)


async def test_openai_connection_error_is_transient():
    def handler(request: httpx.Request) -> httpx.Response:
        raise httpx.ConnectError("refused")

    with pytest.raises(TransientError):
        await _openai(handler).complete(MESSAGES)


class RecordingChatModel(GenericFakeChatModel):
    """A LangChain chat model that records the messages and options it was given."""

    received: list = []
    options: dict = {}

    async def _agenerate(self, messages, *args, **kwargs):
        type(self).received = list(messages)
        type(self).options = {
            k: v for k, v in kwargs.items() if k != "run_manager" and v is not None
        }
        return await super()._agenerate(messages, *args, **kwargs)


async def test_gemini_maps_roles():
    fake = RecordingChatModel(messages=iter([AIMessage("pong")]))

    provider = GeminiProvider("key", "gemma-4-26b-a4b-it", timeout_s=5, chat_model=fake)

    reply = await provider.complete(MESSAGES)

    assert reply == "pong"
    received = RecordingChatModel.received
    assert [type(m) for m in received] == [SystemMessage, HumanMessage, AIMessage]
    assert received[1].content == "How do retries work?"


async def test_gemini_sends_output_token_limit():
    """ChatGoogleGenerativeAI rejects `max_tokens` per call; it takes `max_output_tokens`."""
    fake = RecordingChatModel(messages=iter([AIMessage("pong")]))
    provider = GeminiProvider("key", "gemma-4-26b-a4b-it", timeout_s=5, chat_model=fake)

    await provider.complete(MESSAGES, max_tokens=300, temperature=0.0)

    assert RecordingChatModel.options == {"max_output_tokens": 300, "temperature": 0.0}


def test_build_llm_requires_gemini_key():
    settings = SimpleNamespace(
        LLM_PROVIDER="gemini", GEMINI_API_KEY="", LLM_MODEL="gemma-4-26b-a4b-it", LLM_TIMEOUT_S=60
    )

    with pytest.raises(ValueError, match="GEMINI_API_KEY"):
        build_llm(settings)


def test_build_llm_defaults_to_openai_compatible():
    settings = SimpleNamespace(
        LLM_PROVIDER="openai_compatible",
        LLM_BASE_URL="http://localhost:11434/v1",
        LLM_API_KEY="",
        LLM_MODEL="llama3.1:8b",
        LLM_TIMEOUT_S=60,
        LLM_FALLBACK_MODEL="",
    )

    llm = build_llm(settings)

    assert isinstance(llm, OpenAICompatibleProvider)
    assert llm.model == "llama3.1:8b"
