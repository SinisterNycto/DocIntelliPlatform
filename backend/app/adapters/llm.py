"""LLM providers on LangChain chat models (D5, D6).

`OpenAICompatibleProvider` talks to anything that speaks the OpenAI chat API: Ollama (the
local default), vLLM, LM Studio, OpenAI. `GeminiProvider` talks to the Gemini API, which also
serves Gemma models. `FallbackProvider` puts a backup model behind either (D38).
"""

import asyncio
import logging
from collections.abc import AsyncIterator

import httpx
import openai
from langchain_core.language_models import BaseChatModel
from langchain_core.messages import AIMessage, BaseMessage, HumanMessage, SystemMessage

from app.ports import ChatMessage, LLMProvider, TransientError

logger = logging.getLogger(__name__)

_MESSAGE_TYPES = {"system": SystemMessage, "user": HumanMessage, "assistant": AIMessage}
_TRANSIENT = (
    openai.RateLimitError,
    openai.InternalServerError,
    openai.APIConnectionError,
    httpx.TransportError,
)


def _to_langchain(messages: list[ChatMessage]) -> list[BaseMessage]:
    return [_MESSAGE_TYPES[m.role](content=m.content) for m in messages]


def _is_transient(exc: BaseException | None) -> bool:
    """Rate limits, 5xx and connection failures, also when wrapped by LangChain."""
    while exc is not None:
        if isinstance(exc, _TRANSIENT):
            return True
        status = getattr(exc, "status_code", None) or getattr(exc, "code", None)
        if isinstance(status, int) and (status == 429 or status >= 500):
            return True
        exc = exc.__cause__
    return False


def is_provider_busy(exc: BaseException | None) -> bool:
    """A rate limit or exhausted quota (429) or an overloaded provider (503), also when wrapped."""
    while exc is not None:
        status = getattr(exc, "status_code", None) or getattr(exc, "code", None)
        if isinstance(status, int) and status in (429, 503):
            return True
        exc = exc.__cause__
    return False


def _text(content) -> str:
    """Message content as text (some models return a list of content parts)."""
    if isinstance(content, str):
        return content
    parts = (part.get("text", "") if isinstance(part, dict) else str(part) for part in content)
    return "".join(parts)


class _ChatModelProvider:
    model: str
    _chat: BaseChatModel
    _max_tokens_option = "max_tokens"  # the per-call option name differs between integrations

    def _options(self, max_tokens: int, temperature: float) -> dict:
        return {self._max_tokens_option: max_tokens, "temperature": temperature}

    async def complete(
        self, messages: list[ChatMessage], max_tokens: int = 2048, temperature: float = 0.2
    ) -> str:
        try:
            reply = await self._chat.ainvoke(
                _to_langchain(messages), **self._options(max_tokens, temperature)
            )
        except Exception as exc:
            if _is_transient(exc):
                raise TransientError(str(exc)) from exc
            raise
        return _text(reply.content)

    async def stream(
        self,
        messages: list[ChatMessage],
        max_tokens: int = 2048,
        temperature: float = 0.2,
        usage: dict | None = None,
    ) -> AsyncIterator[str]:
        tokens_in = tokens_out = 0
        try:
            async for chunk in self._chat.astream(
                _to_langchain(messages), **self._options(max_tokens, temperature)
            ):
                reported = getattr(chunk, "usage_metadata", None)
                if usage is not None and reported:
                    # Each chunk carries a delta (langchain-google-genai, which may correct
                    # downwards) or the whole count once (OpenAI, last chunk): the sum is right
                    # for both. The dict stays current, so a cut-off stream keeps what arrived.
                    tokens_in += reported.get("input_tokens", 0)
                    tokens_out += reported.get("output_tokens", 0)
                    usage["in"] = max(tokens_in, 0)
                    usage["out"] = max(tokens_out, 0)
                yield _text(chunk.content)
        except Exception as exc:
            if _is_transient(exc):
                raise TransientError(str(exc)) from exc
            raise


class OpenAICompatibleProvider(_ChatModelProvider):
    def __init__(
        self,
        base_url: str,
        api_key: str,
        model: str,
        timeout_s: float,
        http_async_client: httpx.AsyncClient | None = None,
    ):
        from langchain_openai import ChatOpenAI

        self.model = model
        self._chat = ChatOpenAI(
            base_url=base_url,
            api_key=api_key or "unused",  # Ollama ignores the key; the client requires one
            model=model,
            timeout=timeout_s,
            max_retries=0,  # callers decide: Celery retries, the API answers with an error
            http_async_client=http_async_client,
            stream_usage=True,  # token counts arrive in the last streamed chunk
        )


class GeminiProvider(_ChatModelProvider):
    _max_tokens_option = "max_output_tokens"

    def __init__(
        self, api_key: str, model: str, timeout_s: float, chat_model: BaseChatModel | None = None
    ):
        self.model = model
        if chat_model is None:
            from langchain_google_genai import ChatGoogleGenerativeAI

            chat_model = ChatGoogleGenerativeAI(
                model=model, api_key=api_key, request_timeout=timeout_s, retries=0
            )
        self._chat = chat_model


class FallbackProvider:
    """Asks `main`, and `backup` instead when `main` gives no answer text: it is busy or
    unreachable, finishes empty, or says nothing within `first_token_timeout_s`.

    Once text has been passed on there is no switch, since it cannot be taken back. Other errors
    (a bad key or request) are raised as they are. `model` is the main one; a streamed answer
    from the backup names it in `usage["model"]`."""

    def __init__(self, main: LLMProvider, backup: LLMProvider, first_token_timeout_s: float):
        self.model = main.model
        self._main = main
        self._backup = backup
        self._first_token_timeout_s = first_token_timeout_s

    def _switch(self, reason: str) -> None:
        logger.warning("using the backup model: the main model %s", reason)

    async def complete(
        self, messages: list[ChatMessage], max_tokens: int = 2048, temperature: float = 0.2
    ) -> str:
        try:
            async with asyncio.timeout(self._first_token_timeout_s):
                reply = await self._main.complete(messages, max_tokens, temperature)
        except TimeoutError:
            self._switch("was too slow")
        except TransientError:
            self._switch("is unavailable")
        else:
            if reply.strip():
                return reply
            self._switch("gave an empty answer")
        return await self._backup.complete(messages, max_tokens, temperature)

    async def stream(
        self,
        messages: list[ChatMessage],
        max_tokens: int = 2048,
        temperature: float = 0.2,
        usage: dict | None = None,
    ) -> AsyncIterator[str]:
        main = self._main.stream(messages, max_tokens, temperature, usage=usage)
        try:
            first = ""
            try:
                # Covers the wait for the first text only, so it never spans a yield.
                async with asyncio.timeout(self._first_token_timeout_s):
                    async for piece in main:
                        if piece:
                            first = piece
                            break
            except TimeoutError:
                self._switch("was too slow to start")
            except TransientError:
                self._switch("is unavailable")
            else:
                if first:
                    yield first
                    async for piece in main:
                        yield piece
                    return
                self._switch("gave an empty answer")
        finally:
            await main.aclose()

        if usage is not None:
            usage.clear()  # the main model's partial counts are not this answer's
            usage["model"] = self._backup.model
        backup = self._backup.stream(messages, max_tokens, temperature, usage=usage)
        try:
            async for piece in backup:
                yield piece
        finally:
            await backup.aclose()


def _build_model(settings, model: str) -> LLMProvider:
    if settings.LLM_PROVIDER == "gemini":
        if not settings.GEMINI_API_KEY:
            raise ValueError("LLM_PROVIDER=gemini needs GEMINI_API_KEY")
        return GeminiProvider(settings.GEMINI_API_KEY, model, settings.LLM_TIMEOUT_S)
    return OpenAICompatibleProvider(
        settings.LLM_BASE_URL, settings.LLM_API_KEY, model, settings.LLM_TIMEOUT_S
    )


def build_llm(settings) -> LLMProvider:
    main = _build_model(settings, settings.LLM_MODEL)
    if not settings.LLM_FALLBACK_MODEL:
        return main
    return FallbackProvider(
        main,
        _build_model(settings, settings.LLM_FALLBACK_MODEL),
        settings.LLM_FIRST_TOKEN_TIMEOUT_S,
    )
