"""OpenTelemetry traces and metrics, off unless `OTEL_ENABLED` is set (docs/spikes, phase 7 §6)."""

from app.telemetry.setup import configure, shutdown
from app.telemetry.spans import SpanHandle, annotate, emit, enabled, record, span, start

__all__ = [
    "SpanHandle",
    "annotate",
    "configure",
    "emit",
    "enabled",
    "record",
    "shutdown",
    "span",
    "start",
]
