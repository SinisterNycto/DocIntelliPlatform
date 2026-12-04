"""The events of a streamed answer (`POST /api/threads/{id}/messages`).

Each is sent as `event: <name>` with its model as JSON `data`. The models are listed in the
OpenAPI schema (`install_openapi`) so clients can generate their types.
"""

from typing import Literal

from pydantic import BaseModel

from app.api.responses import CitationOut


class PassageOut(BaseModel):
    """One document of the prompt, numbered from 1 like the `[n]` markers of the answer."""

    n: int
    chunk_id: str
    document_id: str
    label: str
    url: str | None = None
    page: int | None = None
    heading_path: list[str]
    text: str


class RetrievalEvent(BaseModel):
    """First event: what was retrieved. `passages` may be empty (nothing ready to read)."""

    thread_id: str
    user_message_id: str
    message_id: str
    query: str
    passages: list[PassageOut]


class TokenEvent(BaseModel):
    """A piece of the answer text, as the model wrote it (markers not yet validated)."""

    text: str


class CitationsEvent(BaseModel):
    """`content` is the final answer (invalid `[n]` markers removed): replace the streamed text."""

    content: str
    citations: list[CitationOut]


class DoneEvent(BaseModel):
    """Last event of a stored answer."""

    message_id: str
    grounded: bool
    refused: bool


class ErrorEvent(BaseModel):
    """Last event of a failed answer. Text streamed so far is kept as an `error` message;
    `message_id` is null when no message could be stored."""

    code: Literal["retrieval_timeout", "llm_timeout", "llm_error", "llm_busy", "internal"]
    message: str
    message_id: str | None = None


EVENT_MODELS = (
    RetrievalEvent,
    PassageOut,
    TokenEvent,
    CitationsEvent,
    CitationOut,
    DoneEvent,
    ErrorEvent,
)
