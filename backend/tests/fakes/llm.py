import asyncio
from collections.abc import AsyncIterator, Callable

from app.ports import ChatMessage


class ScriptedLLM:
    """LLMProvider that returns canned replies (or computes them) and records every call."""

    model = "scripted"

    def __init__(
        self,
        replies: list[str] | Callable[[list[ChatMessage]], str],
        delay_s: float = 0.0,
        raise_after: int | None = None,
        hang_after: int | None = None,
        error: Exception | None = None,
    ):
        self._replies = replies
        self.delay_s = delay_s
        # `stream` raises (or never yields again) once this many pieces have been sent.
        self.raise_after = raise_after
        self.hang_after = hang_after
        self.error = error or RuntimeError("scripted failure")  # what `raise_after` raises
        self.calls: list[list[ChatMessage]] = []

    async def complete(
        self, messages: list[ChatMessage], max_tokens: int = 2048, temperature: float = 0.2
    ) -> str:
        self.calls.append(list(messages))
        if self.delay_s:
            await asyncio.sleep(self.delay_s)
        if callable(self._replies):
            return self._replies(messages)
        return self._replies.pop(0)

    async def stream(
        self,
        messages: list[ChatMessage],
        max_tokens: int = 2048,
        temperature: float = 0.2,
        usage: dict | None = None,
    ) -> AsyncIterator[str]:
        reply = await self.complete(messages, max_tokens, temperature)
        if usage is not None:
            usage["in"] = sum(len(m.content) for m in messages) // 4
            usage["out"] = len(reply) // 4
        for sent, start in enumerate(range(0, len(reply), 4)):
            if self.raise_after is not None and sent >= self.raise_after:
                raise self.error
            if self.hang_after is not None and sent >= self.hang_after:
                await asyncio.Event().wait()
            yield reply[start : start + 4]
