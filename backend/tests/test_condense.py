import pytest

from app.rag.condense import condense
from tests.fakes.llm import ScriptedLLM

QUESTION = "And for the pool?"
HISTORY = [
    {"role": "user", "content": "How do I configure timeouts in httpx?"},
    {"role": "assistant", "content": "Pass a Timeout object."},
]


def _llm(services, reply="What is the pool timeout in httpx?", **kwargs):
    services.llm = ScriptedLLM(reply if callable(reply) else [reply], **kwargs)
    return services.llm


@pytest.mark.parametrize("strategy", ["llm", "llm_full", "concat", "none"])
async def test_no_history_means_no_rewrite_and_no_llm_call(services, strategy):
    llm = _llm(services)

    assert await condense(services, QUESTION, [], strategy) == QUESTION
    assert llm.calls == []


async def test_llm_strategy_rewrites_using_the_history(services):
    llm = _llm(services)

    result = await condense(services, QUESTION, HISTORY, "llm")

    assert result == "What is the pool timeout in httpx?"
    prompt = llm.calls[0][0].content
    assert "User: How do I configure timeouts in httpx?" in prompt
    assert "Assistant: Pass a Timeout object." in prompt
    assert prompt.rstrip().endswith("Standalone question:")
    assert QUESTION in prompt


async def test_llm_strategy_reads_only_the_last_four_messages(services):
    llm = _llm(services)
    history = [{"role": "user", "content": f"message {n}"} for n in range(6)]

    await condense(services, QUESTION, history, "llm")

    prompt = llm.calls[0][0].content
    assert "message 1" not in prompt and "message 2" in prompt and "message 5" in prompt


async def test_llm_full_strategy_reads_six_messages_and_cuts_long_answers(services):
    llm = _llm(services)
    history = [{"role": "user", "content": f"question {n}"} for n in range(8)]
    history[-1] = {"role": "assistant", "content": "x" * 1000}

    await condense(services, QUESTION, history, "llm_full")

    prompt = llm.calls[0][0].content
    assert "question 1" not in prompt and "question 2" in prompt
    assert "x" * 300 in prompt and "x" * 301 not in prompt
    assert "standalone question only" in prompt.lower()


@pytest.mark.parametrize(
    ("reply", "expected"),
    [
        (
            "Standalone question: What about pools?\nBecause you asked about timeouts.",
            "What about pools?",
        ),
        ("  What about pools?  ", "What about pools?"),
        ("q" * 600, "q" * 500),
        ("", QUESTION),
        ("\n\n", QUESTION),
    ],
)
async def test_llm_output_is_cleaned(services, reply, expected):
    _llm(services, reply)

    assert await condense(services, QUESTION, HISTORY, "llm") == expected


async def test_timeout_falls_back_to_the_question(services):
    _llm(services, delay_s=0.3)

    assert await condense(services, QUESTION, HISTORY, "llm", timeout_s=0.05) == QUESTION


async def test_provider_error_falls_back_to_the_question(services):
    def explode(messages):
        raise RuntimeError("provider down")

    _llm(services, explode)

    assert await condense(services, QUESTION, HISTORY, "llm") == QUESTION


async def test_concat_joins_the_last_user_message_and_the_question(services):
    llm = _llm(services)

    result = await condense(services, QUESTION, HISTORY, "concat")

    assert result == "How do I configure timeouts in httpx? And for the pool?"
    assert llm.calls == []


async def test_concat_without_a_user_message_uses_the_question(services):
    history = [{"role": "assistant", "content": "Hello"}]

    assert await condense(services, QUESTION, history, "concat") == QUESTION


async def test_none_strategy_returns_the_question(services):
    llm = _llm(services)

    assert await condense(services, QUESTION, HISTORY, "none") == QUESTION
    assert llm.calls == []
