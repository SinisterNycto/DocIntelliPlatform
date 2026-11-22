"""Opt-in: `pytest -m llm` asks the real provider configured by LLM_TEST_* variables.

conftest blanks the real keys, so these read their own: LLM_TEST_PROVIDER, LLM_TEST_MODEL,
LLM_TEST_BASE_URL (openai_compatible) or LLM_TEST_GEMINI_API_KEY (gemini).
"""

import os
from types import SimpleNamespace

import pytest

from app.adapters.llm import build_llm
from app.ports import ChatMessage

pytestmark = pytest.mark.llm


@pytest.fixture
def provider():
    name = os.environ.get("LLM_TEST_PROVIDER")
    if not name:
        pytest.skip("set LLM_TEST_PROVIDER (and its model/key) to run llm contract tests")
    return build_llm(
        SimpleNamespace(
            LLM_PROVIDER=name,
            LLM_MODEL=os.environ["LLM_TEST_MODEL"],
            LLM_BASE_URL=os.environ.get("LLM_TEST_BASE_URL", "http://localhost:11434/v1"),
            LLM_API_KEY=os.environ.get("LLM_TEST_API_KEY", ""),
            GEMINI_API_KEY=os.environ.get("LLM_TEST_GEMINI_API_KEY", ""),
            LLM_TIMEOUT_S=60,
        )
    )


async def test_real_provider_answers(provider):
    reply = await provider.complete(
        [
            ChatMessage("system", "You follow instructions exactly."),
            ChatMessage("user", "Reply with the single word: pong"),
        ],
        max_tokens=256,
    )

    assert "pong" in reply.lower()


async def test_real_provider_streams(provider):
    pieces = [
        p async for p in provider.stream([ChatMessage("user", "Reply with the single word: pong")])
    ]

    assert "pong" in "".join(pieces).lower()
