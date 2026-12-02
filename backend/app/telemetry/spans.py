"""Hand-written spans and metrics: the only place that sets a span or metric attribute.

Nothing here records free text. A span name must be one of `SPAN_NAMES` and a metric one of
`METRICS`; an attribute key must be in `ALLOWED` and its value must have the right type and the
shape of that key: an ObjectId for the two ids, a short plain word (letters, digits, `_`, `-`) for
`stage`, `tool`, `outcome` and `error.code`, a model id for `model`, a route template for
`http.route`. URLs, file names and free text fit none of these. Anything else is dropped
silently, so a call site that passes a URL, a file name or user text by mistake leaks nothing
(a second line of defence: call sites pass constants, settings, ids and fixed codes).
Exceptions are never recorded: a failing span gets the status ERROR with no description, and
only the exception's class name as `error.code`. All of it is a no-op until
`app.telemetry.setup.configure` has installed a tracer and a meter, and no failure inside this
module reaches the caller.
"""

import logging
import re
from collections.abc import Iterator
from contextlib import contextmanager
from dataclasses import dataclass, field
from typing import Any

from opentelemetry import context as otel_context
from opentelemetry import trace
from opentelemetry.metrics import Meter
from opentelemetry.trace import Span, SpanKind, Status, StatusCode, Tracer

logger = logging.getLogger(__name__)

ALLOWED = frozenset(
    {
        "http.route",
        "http.request.method",
        "http.response.status_code",
        "stage",
        "count",
        "duration_ms",
        "model",
        "error.code",
        "tool",
        "outcome",
        "project.id",
        "document.id",
    }
)

SPAN_NAMES = frozenset(
    {
        "http.request",
        "retrieval",
        "retrieval.stage",
        "llm",
        "ingest.task",
        "ingest.stage",
        "source.sync",
        "mcp.tool",
    }
)

# metric -> (instrument name, kind, description)
METRICS: dict[str, tuple[str, str, str]] = {
    "request.duration": ("docintelli.request.duration", "histogram", "HTTP request duration, ms"),
    "retrieval.duration": ("docintelli.retrieval.duration", "histogram", "Retrieval time, ms"),
    "chat.ttft": ("docintelli.chat.ttft", "histogram", "Time to the first answer token, ms"),
    "answer.duration": ("docintelli.answer.duration", "histogram", "Whole answer time, ms"),
    "ingest.documents": ("docintelli.ingest.documents", "counter", "Ingested documents by outcome"),
    "mcp.calls": ("docintelli.mcp.calls", "counter", "MCP tool calls by tool and outcome"),
}

# Aliases so call sites can use keyword arguments for the dotted keys.
_ALIASES = {
    "document_id": "document.id",
    "project_id": "project.id",
    "error_code": "error.code",
    "http_route": "http.route",
}
_WORD = re.compile(r"^[A-Za-z0-9_-]{1,64}$")  # stage, tool, outcome, error code: no `.`, `:`, `/`
_OBJECT_ID = re.compile(r"^[0-9a-f]{24}$")  # project and document ids
_ROUTE = re.compile(r"^[A-Za-z0-9._:/{}-]{1,200}$")  # a route template, braces included
# A model id: `llama3.1:8b`, `gemini-2.5-flash`, `models/x`, `org/name:tag`. At most one `/`.
_MODEL = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._:-]{0,79}(?:/[A-Za-z0-9][A-Za-z0-9._:-]{0,79})?$")
_FILE_LIKE = re.compile(r"\.[A-Za-z]{1,5}$")  # ends in `.pdf`, `.md`, ...: a file name, not a model
_VALUE_PATTERNS = {
    "http.route": _ROUTE,
    "project.id": _OBJECT_ID,
    "document.id": _OBJECT_ID,
}


def _valid_string(key: str, value: str) -> bool:
    if key == "model":
        return len(value) <= 80 and bool(_MODEL.match(value)) and not _FILE_LIKE.search(value)
    return bool((_VALUE_PATTERNS.get(key) or _WORD).match(value))


_NUMBER_KEYS = frozenset({"count", "duration_ms", "http.response.status_code"})


def _clean(attributes: dict[str, Any]) -> dict[str, str | int | float]:
    """The allowed attributes whose values have the expected type and shape."""
    clean: dict[str, str | int | float] = {}
    for key, value in attributes.items():
        key = _ALIASES.get(key, key)
        if key not in ALLOWED or value is None or isinstance(value, bool):
            continue
        if key in _NUMBER_KEYS:
            if isinstance(value, int | float):
                clean[key] = value
        elif isinstance(value, str) and _valid_string(key, value):
            clean[key] = value
    return clean


@dataclass
class _State:
    tracer: Tracer | None = None
    meter: Meter | None = None
    instruments: dict[str, Any] = field(default_factory=dict)


_state = _State()


def install(tracer: Tracer, meter: Meter) -> None:
    instruments: dict[str, Any] = {}
    for key, (name, kind, description) in METRICS.items():
        create = meter.create_histogram if kind == "histogram" else meter.create_counter
        instruments[key] = create(
            name, unit="ms" if kind == "histogram" else "1", description=description
        )
    _state.instruments = instruments
    _state.meter = meter
    _state.tracer = tracer


def reset() -> None:
    _state.tracer = _state.meter = None
    _state.instruments = {}


def enabled() -> bool:
    return _state.tracer is not None


class SpanHandle:
    """What a span block yields. Every method is safe to call when telemetry is off."""

    def __init__(self, span: Span | None = None):
        self._span = span
        self._ended = False

    def set(self, **attributes: Any) -> None:
        if self._span is None or self._ended:
            return
        try:
            for key, value in _clean(attributes).items():
                self._span.set_attribute(key, value)
        except Exception:
            logger.debug("telemetry: could not set attributes", exc_info=True)

    def fail(self, code: str | None = None) -> None:
        """Mark the span as failed. The status has no description, so no message can reach it."""
        if self._span is None or self._ended:
            return
        try:
            self._span.set_status(Status(StatusCode.ERROR))
            if code:
                self.set(error_code=code)
        except Exception:
            logger.debug("telemetry: could not set the status", exc_info=True)

    def end(self, **attributes: Any) -> None:
        """End a span made with `start` (once; later calls do nothing)."""
        if self._span is None or self._ended:
            return
        self.set(**attributes)
        self._ended = True
        try:
            self._span.end()
        except Exception:
            logger.debug("telemetry: could not end a span", exc_info=True)


_NOOP = SpanHandle()


def _begin(name: str, kind: SpanKind, attributes: dict[str, Any], start_time: int | None = None):
    tracer = _state.tracer
    if tracer is None:
        return None
    try:
        span = tracer.start_span(
            name if name in SPAN_NAMES else "unknown",
            kind=kind,
            start_time=start_time,
            record_exception=False,
            set_status_on_exception=False,
        )
    except Exception:
        logger.debug("telemetry: could not start a span", exc_info=True)
        return None
    handle = SpanHandle(span)
    handle.set(**attributes)
    return handle


@contextmanager
def span(
    name: str, *, expected: tuple[type[Exception], ...] = (), **attributes: Any
) -> Iterator[SpanHandle]:
    """A span that is current inside the block. An exception marks it failed (ERROR, no
    description; `error.code` is the exception's class name) and propagates unchanged. An
    exception of an `expected` type (a task's retry signal) propagates without marking it."""
    kind = SpanKind.SERVER if name == "http.request" else SpanKind.INTERNAL
    handle = _begin(name, kind, attributes)
    if handle is None:
        yield _NOOP
        return
    token = None
    try:
        token = otel_context.attach(trace.set_span_in_context(handle._span))
    except Exception:
        logger.debug("telemetry: could not attach a span", exc_info=True)
    try:
        yield handle
    except Exception as exc:
        if not isinstance(exc, expected):
            handle.fail(type(exc).__name__)
        raise
    finally:
        try:
            if token is not None:
                otel_context.detach(token)
        except Exception:
            logger.debug("telemetry: could not detach a span", exc_info=True)
        handle.end()


def start(name: str, **attributes: Any) -> SpanHandle:
    """A span that is not made current, for work that spans yields of a generator. Call `end`."""
    return _begin(name, SpanKind.INTERNAL, attributes) or _NOOP


def emit(
    name: str, start_ns: int, elapsed_ms: float, *, failed: bool = False, **attributes: Any
) -> None:
    """A span for work already done, under the current span (stage timings measured elsewhere).
    Its `duration_ms` attribute is `elapsed_ms`; `failed` gives it the status ERROR."""
    handle = _begin(
        name, SpanKind.INTERNAL, {**attributes, "duration_ms": round(elapsed_ms, 3)}, start_ns
    )
    if handle is None:
        return
    if failed:
        handle.fail()
    try:
        handle._ended = True
        handle._span.end(end_time=start_ns + max(int(elapsed_ms * 1_000_000), 0))
    except Exception:
        logger.debug("telemetry: could not emit a span", exc_info=True)


def annotate(**attributes: Any) -> None:
    """Allowed attributes on the span that is current now (e.g. the failure code of a task)."""
    if _state.tracer is None:
        return
    current = trace.get_current_span()
    if current.get_span_context().is_valid:
        SpanHandle(current).set(**attributes)


def record(metric: str, value: float, **attributes: Any) -> None:
    """One measurement of a known metric. Unknown metrics and attributes are dropped."""
    instrument = _state.instruments.get(metric)
    if instrument is None:
        return
    try:
        if METRICS[metric][1] == "counter":
            instrument.add(value, _clean(attributes))
        else:
            instrument.record(value, _clean(attributes))
    except Exception:
        logger.debug("telemetry: could not record a metric", exc_info=True)
