"""Read-only telemetry access through an allowlisted catalogue of templated queries.

Agents never write PromQL, LogQL or API calls themselves. They name a template and supply parameters; the
catalogue validates every parameter against a strict pattern before rendering, so evidence gathering cannot be
steered into arbitrary queries by model output or by hostile log content.
"""
