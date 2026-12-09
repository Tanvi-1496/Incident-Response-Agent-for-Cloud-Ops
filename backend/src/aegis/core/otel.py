"""OpenTelemetry tracing for AEGIS itself (enabled when AEGIS_OTEL_ENDPOINT is set).

LLM calls and agent nodes create spans with GenAI semantic-convention attributes
(gen_ai.system, gen_ai.request.model, gen_ai.usage.input_tokens …), so investigations can be inspected
in Jaeger with the same stack that observes the demo system.
"""

from __future__ import annotations

from typing import Any

from opentelemetry import trace
from opentelemetry.sdk.resources import Resource
from opentelemetry.sdk.trace import TracerProvider
from opentelemetry.sdk.trace.export import BatchSpanProcessor

from aegis.core.config import get_settings

_configured = False


def configure_tracer(service_name: str) -> None:
    global _configured
    endpoint = get_settings().otel_endpoint
    if _configured or not endpoint:
        return
    from opentelemetry.exporter.otlp.proto.grpc.trace_exporter import OTLPSpanExporter

    provider = TracerProvider(
        resource=Resource.create({"service.name": service_name, "service.namespace": "aegis"})
    )
    provider.add_span_processor(BatchSpanProcessor(OTLPSpanExporter(endpoint=endpoint, insecure=True)))
    trace.set_tracer_provider(provider)
    _configured = True


def setup_tracing(app: Any, service_name: str) -> None:
    configure_tracer(service_name)
    if not get_settings().otel_endpoint:
        return
    from opentelemetry.instrumentation.fastapi import FastAPIInstrumentor

    FastAPIInstrumentor.instrument_app(app, excluded_urls="healthz,readyz,metrics,api/v1/stream")


def tracer(name: str = "aegis") -> trace.Tracer:
    return trace.get_tracer(name)
