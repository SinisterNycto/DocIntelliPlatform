"""Installs the tracer and meter. Nothing is built, started or sent unless `OTEL_ENABLED` is set.

The providers are private (never made the global ones), so no library's auto-instrumentation can
pick them up. Exporter endpoints come from the standard `OTEL_EXPORTER_OTLP_TRACES_ENDPOINT` and
`OTEL_EXPORTER_OTLP_METRICS_ENDPOINT` variables. Export happens on background threads, so a
collector that is down or slow never holds up a request or a task.
"""

import logging
import os
import threading
from dataclasses import dataclass

from opentelemetry.sdk.metrics import MeterProvider
from opentelemetry.sdk.metrics.export import MetricReader
from opentelemetry.sdk.resources import Resource
from opentelemetry.sdk.trace import TracerProvider
from opentelemetry.sdk.trace.export import (
    BatchSpanProcessor,
    SimpleSpanProcessor,
    SpanExporter,
)

from app.core.config import settings
from app.telemetry import spans

logger = logging.getLogger(__name__)

SCOPE = "docintelli"
METRIC_INTERVAL_MS = 15_000  # unless OTEL_METRIC_EXPORT_INTERVAL says otherwise


@dataclass
class Exporters:
    """Replacements for the OTLP exporters (tests pass in-memory ones)."""

    span_exporter: SpanExporter
    metric_reader: MetricReader


@dataclass
class _Runtime:
    tracer_provider: TracerProvider
    meter_provider: MeterProvider


_runtime: _Runtime | None = None


def is_configured() -> bool:
    return _runtime is not None


def _otlp() -> Exporters:
    from opentelemetry.exporter.otlp.proto.http.metric_exporter import OTLPMetricExporter
    from opentelemetry.exporter.otlp.proto.http.trace_exporter import OTLPSpanExporter
    from opentelemetry.sdk.metrics.export import PeriodicExportingMetricReader

    interval = None if "OTEL_METRIC_EXPORT_INTERVAL" in os.environ else METRIC_INTERVAL_MS
    return Exporters(
        span_exporter=OTLPSpanExporter(),
        metric_reader=PeriodicExportingMetricReader(
            OTLPMetricExporter(), export_interval_millis=interval
        ),
    )


def configure(service_name: str, exporters: Exporters | None = None) -> None:
    """Start tracing and metrics for this process. A no-op unless `OTEL_ENABLED`, and when already
    configured. A failure to set up is logged and leaves telemetry off: it never stops the app."""
    global _runtime
    if not settings.OTEL_ENABLED or _runtime is not None:
        return
    try:
        resource = Resource.create({"service.name": service_name})
        batch = exporters is None
        exporters = exporters or _otlp()
        tracer_provider = TracerProvider(resource=resource, shutdown_on_exit=False)
        processor = BatchSpanProcessor if batch else SimpleSpanProcessor
        tracer_provider.add_span_processor(processor(exporters.span_exporter))
        meter_provider = MeterProvider(
            resource=resource, metric_readers=[exporters.metric_reader], shutdown_on_exit=False
        )
        spans.install(tracer_provider.get_tracer(SCOPE), meter_provider.get_meter(SCOPE))
        _runtime = _Runtime(tracer_provider, meter_provider)
    except Exception as exc:
        logger.warning("telemetry could not start, continuing without it: %s", type(exc).__name__)
        spans.reset()


def shutdown(timeout_ms: int = 2000) -> None:
    """Flush and stop. Gives up after `timeout_ms` (an unreachable collector is retried in a
    background thread that is abandoned), so a worker or the API can always exit."""
    global _runtime
    runtime, _runtime = _runtime, None
    spans.reset()
    if runtime is None:
        return

    def stop() -> None:
        for provider in (runtime.tracer_provider, runtime.meter_provider):
            try:
                provider.shutdown()
            except Exception as exc:
                logger.warning("telemetry shutdown failed: %s", type(exc).__name__)

    worker = threading.Thread(target=stop, name="telemetry-shutdown", daemon=True)
    worker.start()
    worker.join(timeout_ms / 1000)
    if worker.is_alive():
        logger.warning("telemetry did not flush within %d ms; dropping what is left", timeout_ms)
