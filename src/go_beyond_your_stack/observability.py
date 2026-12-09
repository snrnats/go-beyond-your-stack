"""Tracing of every LLM call to a local Arize Phoenix: the prompt, the response, the tokens and
the retries of each agent run, to inspect in Phoenix's UI.

On by default, to the Phoenix `make infra` starts at http://localhost:6006; an empty
`PHOENIX_COLLECTOR_ENDPOINT` turns it off.
"""

from openinference.instrumentation.pydantic_ai import OpenInferenceSpanProcessor
from opentelemetry import trace
from opentelemetry.exporter.otlp.proto.http.trace_exporter import OTLPSpanExporter
from opentelemetry.sdk.resources import Resource
from opentelemetry.sdk.trace import TracerProvider
from opentelemetry.sdk.trace.export import BatchSpanProcessor
from pydantic_ai import Agent

# The Phoenix project every trace goes to; `service_name` tells the service and the command apart.
PHOENIX_PROJECT = "go-beyond-your-stack"


def configure_observability(service_name: str, phoenix_endpoint: str) -> None:
    """Send a trace of every pydantic-ai agent run in this process to Phoenix at
    `phoenix_endpoint`, its base URL; do nothing when it's empty.
    """
    if not phoenix_endpoint:
        return
    provider = TracerProvider(
        resource=Resource.create(
            {"service.name": service_name, "openinference.project.name": PHOENIX_PROJECT}
        )
    )
    # Rewrites pydantic-ai's spans in the conventions Phoenix renders as LLM calls. It has to come
    # before the exporter, which sends each span as the processors before it left it.
    provider.add_span_processor(OpenInferenceSpanProcessor())
    provider.add_span_processor(
        BatchSpanProcessor(OTLPSpanExporter(endpoint=f"{phoenix_endpoint.rstrip('/')}/v1/traces"))
    )
    trace.set_tracer_provider(provider)
    Agent.instrument_all()
