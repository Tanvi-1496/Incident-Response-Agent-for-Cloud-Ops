"""The query catalogue: every telemetry query AEGIS can run."""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from typing import Literal

Kind = Literal["metric", "log", "trace", "change"]
Source = Literal["prometheus", "loki", "jaeger", "aegis"]

_PATTERNS: dict[str, re.Pattern[str]] = {
    "service": re.compile(r"^[a-z0-9][a-z0-9-]{0,62}$"),
    "namespace": re.compile(r"^[a-z0-9][a-z0-9-]{0,62}$"),
    "peer": re.compile(r"^[a-z0-9][a-z0-9-]{0,62}$"),
    "text": re.compile(r"^[A-Za-z0-9 _.:/\"'=-]{1,120}$"),
    "route": re.compile(r"^/[A-Za-z0-9/_{}.-]{0,120}$"),
}


class TemplateError(ValueError):
    """Unknown template or an invalid parameter. Never reaches a backend."""


@dataclass(frozen=True)
class QueryTemplate:
    name: str
    kind: Kind
    source: Source
    description: str
    template: str
    params: tuple[str, ...]
    unit: str = ""
    # Direction in which the signal is "bad": used for baseline comparisons.
    worse_when: Literal["higher", "lower", "either"] = "higher"
    defaults: dict[str, str] = field(default_factory=dict)
    # USE-method saturation: the level at which the resource is full. A bounded, quantised signal (a 5-slot
    # pool moves in 20 % steps) can sit at capacity without looking unusual to a z-score; time spent at
    # capacity is the meaningful test.
    saturation: float | None = None

    def render(self, params: dict[str, str]) -> str:
        values = {**self.defaults, **params}
        unknown = set(params) - set(self.params)
        if unknown:
            raise TemplateError(f"{self.name}: unexpected parameter(s) {sorted(unknown)}")
        out = self.template
        for p in self.params:
            v = values.get(p)
            if v is None:
                raise TemplateError(f"{self.name}: missing parameter {p!r}")
            pat = _PATTERNS.get(p, _PATTERNS["text"])
            if not pat.fullmatch(v):
                raise TemplateError(f"{self.name}: invalid value for {p!r}")
            out = out.replace("{" + p + "}", v.replace('"', '\\"'))
        return out


_T = [
    # --- metrics (Prometheus recording rules; see observability/prometheus/rules) ---
    QueryTemplate(
        "service_inventory",
        "metric",
        "prometheus",
        "Services currently reporting request metrics (used by Sentinel to know what to watch)",
        "group by (namespace, service) (service:http_requests:rate1m)",
        (),
    ),
    QueryTemplate(
        "error_ratio",
        "metric",
        "prometheus",
        "Share of requests answered with 5xx",
        'service:http_errors:ratio_rate1m{service="{service}"}',
        ("service",),
        "ratio",
    ),
    QueryTemplate(
        "request_rate",
        "metric",
        "prometheus",
        "Requests per second",
        'service:http_requests:rate1m{service="{service}"}',
        ("service",),
        "req/s",
        "either",
    ),
    QueryTemplate(
        "latency_p95",
        "metric",
        "prometheus",
        "95th percentile latency",
        'service:http_latency_p95:1m{service="{service}"}',
        ("service",),
        "s",
    ),
    QueryTemplate(
        "cpu_usage",
        "metric",
        "prometheus",
        "CPU seconds per second",
        'service:cpu_usage:rate1m{service="{service}"}',
        ("service",),
        "cores",
    ),
    QueryTemplate(
        "memory_rss",
        "metric",
        "prometheus",
        "Resident memory",
        'service:memory_rss:bytes{service="{service}"}',
        ("service",),
        "bytes",
    ),
    QueryTemplate(
        "db_pool_utilisation",
        "metric",
        "prometheus",
        "Database connection pool in use / size",
        'service:db_pool:utilisation{service="{service}"}',
        ("service",),
        "ratio",
        saturation=0.99,
    ),
    QueryTemplate(
        "upstream_errors",
        "metric",
        "prometheus",
        "Client-side errors calling each peer",
        'service:upstream_errors:rate1m{service="{service}"}',
        ("service",),
        "err/s",
    ),
    QueryTemplate(
        "availability",
        "metric",
        "prometheus",
        "Scrape target up (1) or down (0)",
        'min(up{job="meridian", service="{service}"})',
        ("service",),
        "",
        "lower",
    ),
    QueryTemplate(
        "build_info",
        "metric",
        "prometheus",
        "Running build version per instance",
        'meridian_build_info{service="{service}"}',
        ("service",),
        "",
        "either",
    ),
    # --- logs (Loki; "level" is a stream label set by Alloy, so no query-time JSON parsing is needed) ---
    QueryTemplate(
        "error_logs",
        "log",
        "loki",
        "Error-level log lines",
        '{service="{service}", level=~"ERROR|CRITICAL"}',
        ("service",),
    ),
    QueryTemplate(
        "log_volume_by_level",
        "log",
        "loki",
        "Log lines per second by level",
        'sum by (level) (count_over_time({service="{service}"}[1m])) / 60',
        ("service",),
        "lines/s",
    ),
    QueryTemplate(
        "logs_matching",
        "log",
        "loki",
        "Lines containing a literal string",
        '{service="{service}"} |= "{text}"',
        ("service", "text"),
    ),
    # --- traces (Jaeger HTTP API; the "query" is a description of the search) ---
    QueryTemplate(
        "error_traces",
        "trace",
        "jaeger",
        "Recent traces with an error span",
        "service={service} tags=error:true",
        ("service",),
    ),
    QueryTemplate(
        "slow_traces",
        "trace",
        "jaeger",
        "Traces slower than 500 ms",
        "service={service} minDuration=500ms",
        ("service",),
    ),
    # --- changes (AEGIS change log) ---
    QueryTemplate(
        "recent_changes",
        "change",
        "aegis",
        "Deployments, config and scale changes",
        "target={service}",
        ("service",),
    ),
]

CATALOGUE: dict[str, QueryTemplate] = {t.name: t for t in _T}


def get_template(name: str) -> QueryTemplate:
    try:
        return CATALOGUE[name]
    except KeyError:
        raise TemplateError(f"unknown query template {name!r}") from None
