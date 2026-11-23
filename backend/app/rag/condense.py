"""Turning a follow-up question into a standalone one for retrieval (phase 4, step 6).

Strategies: `llm` (v1's rewrite prompt over the last 4 messages), `llm_full` (a stricter prompt
over the last 6 messages, assistant answers cut to 300 characters), `concat` (the last user
message and the question, no LLM call) and `none` (the question alone).
"""

import asyncio
import logging
from typing import Literal

from app.container import Services
from app.ports import ChatMessage

logger = logging.getLogger(__name__)

Strategy = Literal["llm", "llm_full", "concat", "none"]

CONDENSE_PROMPT = (
    "Given the following conversation and a follow up question, rephrase the follow up question "
    "to be a standalone question containing all necessary context (entities, subjects) from the "
    "conversation. If the question is already standalone, return it as is.\n\n"
    "Chat History:\n{history}\nFollow Up Input: {question}\nStandalone question:"
)
CONDENSE_PROMPT_FULL = (
    "Rewrite the follow up question as a standalone question that can be searched without the "
    "conversation. Keep every identifier, name, number and quoted term from the conversation "
    "exactly as written. If the question is already standalone, return it unchanged. Reply with "
    "the standalone question only, on one line.\n\n"
    "Chat History:\n{history}\nFollow Up Input: {question}\nStandalone question:"
)
MAX_QUERY_CHARS = 500
FULL_HISTORY_MESSAGES = 6
LLM_HISTORY_MESSAGES = 4
FULL_ANSWER_CHARS = 300
_LABEL = "standalone question:"


def _history_text(history: list[dict], messages: int, cut_answers: bool) -> str:
    lines = []
    for message in history[-messages:]:
        role, content = message.get("role", ""), message.get("content", "")
        if cut_answers and role == "assistant":
            content = content[:FULL_ANSWER_CHARS]
        lines.append(f"{role.capitalize()}: {content}\n")
    return "".join(lines)


def _clean(reply: str, fallback: str) -> str:
    """First line of the reply without a repeated label, capped; `fallback` if nothing is left."""
    text = reply.strip().split("\n", 1)[0].strip()
    if text.lower().startswith(_LABEL):
        text = text[len(_LABEL) :].strip()
    return text[:MAX_QUERY_CHARS] or fallback


async def condense(
    services: Services,
    question: str,
    history: list[dict],
    strategy: Strategy,
    timeout_s: float = 5.0,
) -> str:
    """The search query for `question`. `history` is chronological and excludes `question`."""
    if not history or strategy == "none":
        return question
    if strategy == "concat":
        users = [m["content"] for m in history if m.get("role") == "user" and m.get("content")]
        return f"{users[-1]} {question}" if users else question
    if strategy == "llm_full":
        template = CONDENSE_PROMPT_FULL
        transcript = _history_text(history, FULL_HISTORY_MESSAGES, cut_answers=True)
    else:
        template = CONDENSE_PROMPT
        transcript = _history_text(history, LLM_HISTORY_MESSAGES, cut_answers=False)
    prompt = template.format(history=transcript, question=question)
    try:
        reply = await asyncio.wait_for(
            services.llm.complete([ChatMessage("user", prompt)]), timeout=timeout_s
        )
    except Exception as exc:  # timeout or provider error: search with the raw question
        logger.warning("question condensation failed: %s", type(exc).__name__)
        return question
    return _clean(reply, question)
