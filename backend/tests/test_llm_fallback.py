"""The backup model (D38): used only when the main one gives no answer text."""

import asyncio
from datetime import UTC, datetime
from types import SimpleNamespace

import pytest

from app.adapters.llm import FallbackProvider, build_llm
from app.ports import ChatMessage, TransientError
from app.services.chat import _Turn

MESSAGES = [ChatMessage("user", "How do retries work?")]


class Scripted:
    """A provider that plays one script: strings are streamed, exceptions raised, numbers slept."""

    def __init__(self, model: str, *script):
        self.model = model
        self.script = script
        self.calls = 0
        self.closed = False

    async def stream(self, messages, max_tokens=2048, temperature=0.2, usage=None):
        self.calls += 1
        try:
            for step in self.script:
                if isinstance(step, BaseException):
                    raise step
                if isinstance(step, (int, float)):
                    await asyncio.sleep(step)
                    continue
                if usage is not None:
                    usage["out"] = usage.get("out", 0) + 1
                yield step
        finally:
            self.closed = True

    async def complete(self, messages, max_tokens=2048, temperature=0.2):
        return "".join([p async for p in self.stream(messages, max_tokens, temperature)])


def both(main: Scripted, backup: Scripted, wait: float = 5) -> FallbackProvider:
    return FallbackProvider(main, backup, first_token_timeout_s=wait)


async def collect(provider, usage=None) -> str:
    return "".join([p async for p in provider.stream(MESSAGES, usage=usage)])


async def test_a_working_main_model_answers_alone():
    main, backup = Scripted("main", "Hello ", "there"), Scripted("backup", "no")
    usage: dict = {}
    assert await collect(both(main, backup), usage) == "Hello there"
    assert backup.calls == 0
    assert usage == {"out": 2}


@pytest.mark.parametrize(
    "script",
    [
        (TransientError("503"),),
        ("", TransientError("503")),  # a thinking or usage chunk is not answer text
        ("",),  # finished without saying anything
    ],
    ids=["busy", "busy-after-empty-chunk", "empty-answer"],
)
async def test_backup_answers_when_the_main_model_gives_no_text(script):
    main, backup = Scripted("main", *script), Scripted("backup", "From the backup")
    usage: dict = {}
    assert await collect(both(main, backup), usage) == "From the backup"
    assert usage == {"out": 1, "model": "backup"}  # only the backup's counts
    assert main.closed


async def test_backup_answers_when_the_main_model_is_too_slow_to_start():
    main, backup = Scripted("main", 5, "late"), Scripted("backup", "quick")
    assert await collect(both(main, backup, wait=0.05)) == "quick"
    assert main.closed


async def test_the_wait_is_only_for_the_first_text():
    main, backup = Scripted("main", "a", 0.1, "b"), Scripted("backup", "no")
    assert await collect(both(main, backup, wait=0.05)) == "ab"
    assert backup.calls == 0


async def test_no_switch_once_text_has_been_sent():
    main, backup = Scripted("main", "Half an ", TransientError("503")), Scripted("backup", "no")
    with pytest.raises(TransientError):
        await collect(both(main, backup))
    assert backup.calls == 0


async def test_a_bad_request_is_not_retried_on_the_backup():
    main, backup = Scripted("main", ValueError("bad api key")), Scripted("backup", "no")
    with pytest.raises(ValueError):
        await collect(both(main, backup))
    assert backup.calls == 0


async def test_the_backup_failing_too_raises_its_error():
    main = Scripted("main", TransientError("main busy"))
    backup = Scripted("backup", TransientError("backup busy"))
    with pytest.raises(TransientError, match="backup busy"):
        await collect(both(main, backup))


@pytest.mark.parametrize(
    "script", [(TransientError("503"),), (5, "late"), ("",)], ids=["busy", "slow", "empty"]
)
async def test_complete_falls_back_too(script):
    main, backup = Scripted("main", *script), Scripted("backup", "From the backup")
    assert await both(main, backup, wait=0.05).complete(MESSAGES) == "From the backup"


def _settings(**overrides):
    values = {
        "LLM_PROVIDER": "gemini",
        "GEMINI_API_KEY": "test-key",
        "LLM_MODEL": "gemma-4-26b-a4b-it",
        "LLM_FALLBACK_MODEL": "",
        "LLM_TIMEOUT_S": 60,
        "LLM_FIRST_TOKEN_TIMEOUT_S": 15,
    }
    return SimpleNamespace(**{**values, **overrides})


def test_no_backup_unless_one_is_named():
    assert not isinstance(build_llm(_settings()), FallbackProvider)


def test_a_named_backup_wraps_the_main_model():
    llm = build_llm(_settings(LLM_FALLBACK_MODEL="gemini-3.5-flash-lite"))
    assert isinstance(llm, FallbackProvider)
    assert llm.model == "gemma-4-26b-a4b-it"


@pytest.mark.parametrize("usage, expected", [({}, "main"), ({"model": "backup"}, "backup")])
def test_the_trace_records_the_model_that_answered(usage, expected):
    services = SimpleNamespace(
        llm=SimpleNamespace(model="main"),
        embedder=SimpleNamespace(id="embedder"),
        reranker=None,
    )
    turn = _Turn(
        db=None,
        services=services,
        thread={"_id": "t", "project_id": "p"},
        user_id="u",
        lock=None,
        started=0.0,
    )
    turn.usage.update(usage)
    prepared = SimpleNamespace(
        query="q", trace=SimpleNamespace(mode="hybrid", timings={}, candidates=[])
    )
    trace = turn._trace(prepared, "trace", datetime.now(UTC))
    assert trace["models"]["llm"] == expected
