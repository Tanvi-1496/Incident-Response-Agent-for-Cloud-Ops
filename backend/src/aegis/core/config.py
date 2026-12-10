"""Centralised configuration.

All settings come from environment variables prefixed ``AEGIS_`` (or a ``.env`` file in development).
Secrets are typed as ``SecretStr`` so they never appear in logs or reprs. Production refuses to start
with development defaults for secrets.
"""

from __future__ import annotations

from enum import StrEnum
from functools import lru_cache
from typing import Literal

from pydantic import Field, SecretStr, model_validator
from pydantic_settings import BaseSettings, SettingsConfigDict

_DEV_JWT_SECRET = "dev-only-insecure-jwt-secret-change-me"  # noqa: S105 - documented development default
_DEV_WEBHOOK_SECRET = "dev-only-insecure-webhook-secret"  # noqa: S105
_DEV_WARDEN_TOKEN = "dev-only-insecure-warden-token"  # noqa: S105


class Environment(StrEnum):
    DEV = "dev"
    TEST = "test"
    PROD = "prod"


class DataMode(StrEnum):
    """Where incident data comes from. Shown in the UI on every page that is not live."""

    LIVE = "live"
    DEMO = "demo"  # real telemetry from the Meridian demo system under simulated load
    REPLAY = "replay"  # recorded telemetry fixtures


class LLMProviderName(StrEnum):
    GEMINI = "gemini"
    ANTHROPIC = "anthropic"
    OPENAI = "openai"
    OLLAMA = "ollama"
    HEURISTIC = "heuristic"  # deterministic offline reasoner, no network
    REPLAY = "replay"  # recorded LLM responses


class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        env_prefix="AEGIS_",
        env_file=".env",
        env_file_encoding="utf-8",
        extra="ignore",
    )

    env: Environment = Environment.DEV
    data_mode: DataMode = DataMode.DEMO
    log_level: str = "INFO"
    log_json: bool = True
    service_name: str = "aegis-api"

    # --- persistence ---
    database_url: str = "postgresql+asyncpg://aegis:aegis@localhost:5432/aegis"
    redis_url: str = "redis://localhost:6379/0"

    # --- security ---
    jwt_secret: SecretStr = SecretStr(_DEV_JWT_SECRET)
    jwt_ttl_minutes: int = 60
    alert_webhook_secret: SecretStr = SecretStr(_DEV_WEBHOOK_SECRET)
    cors_origins: list[str] = Field(default_factory=lambda: ["http://localhost:5173"])
    rate_limit_per_minute: int = 240
    login_rate_limit_per_minute: int = 10
    bootstrap_admin_password: SecretStr | None = None

    # --- LLM ---
    llm_provider: LLMProviderName = LLMProviderName.HEURISTIC
    llm_fallback: list[LLMProviderName] = Field(default_factory=lambda: [LLMProviderName.HEURISTIC])
    llm_model_fast: str = "gemini-3.8-flash"
    llm_model_strong: str = "gemini-pro-latest"
    llm_timeout_s: float = 60.0
    # HTTP attempts per provider call for transient failures (408/429/5xx) before falling back; 1 = no retry.
    llm_http_attempts: int = Field(default=3, ge=1, le=5)
    llm_temperature: float = 0.0
    llm_replay_dir: str = "fixtures/llm"
    llm_record: bool = False
    gemini_api_key: SecretStr | None = None
    anthropic_api_key: SecretStr | None = None
    openai_api_key: SecretStr | None = None
    ollama_url: str = "http://localhost:11434"

    # --- investigation budgets (tokens per incident, by severity) ---
    budget_tokens_sev1: int = 200_000
    budget_tokens_sev2: int = 120_000
    budget_tokens_sev3: int = 60_000
    budget_tokens_sev4: int = 30_000
    investigation_timeout_s: int = 600
    investigation_settle_s: int = 150  # evidence must cover this long after the first alert's onset
    baseline_minutes: int = 30  # pre-incident window used as the baseline for every comparison
    confidence_threshold: float = 0.6
    max_evidence_rounds: int = 2

    # --- telemetry backends ---
    prometheus_url: str = "http://localhost:9090"
    loki_url: str = "http://localhost:3100"
    jaeger_url: str = "http://localhost:16686"
    topology_refresh_s: int = 300  # Sentinel refreshes the trace-derived service topology this often
    alertmanager_url: str = "http://localhost:9093"
    grafana_url: str = "http://localhost:3000"
    telemetry_timeout_s: float = 10.0
    telemetry_backend: Literal["live", "fixture"] = "live"
    telemetry_fixture_dir: str = "fixtures/telemetry"

    # --- Kubernetes (read-only for the worker; Warden has its own credentials) ---
    kube_enabled: bool = False
    kube_namespaces: list[str] = Field(default_factory=lambda: ["meridian"])

    # --- Warden (remediation executor) ---
    warden_url: str = "http://localhost:8100"
    warden_token: SecretStr = SecretStr(_DEV_WARDEN_TOKEN)
    approval_ttl_minutes: int = 15
    # compose: local simulation through Meridian's admin API (labelled as such everywhere);
    # kubernetes: a namespace-scoped ServiceAccount; dryrun: nothing ever changes (tests, CI).
    warden_executor: Literal["compose", "kubernetes", "dryrun"] = "dryrun"
    warden_opa_url: str | None = None
    warden_meridian_token: SecretStr = SecretStr("")
    warden_meridian_port: int = 8080
    warden_action_timeout_s: int = 60
    remediation_namespaces: list[str] = Field(default_factory=lambda: ["meridian"])
    # Workloads AEGIS may act on. psp-sim stands in for an external payment provider and is deliberately absent.
    remediation_services: list[str] = Field(
        default_factory=lambda: ["gateway", "catalog", "orders", "inventory", "payments"]
    )
    recovery_window_s: int = 120
    auto_plan_remediation: bool = True  # plan (never execute) as soon as a root cause is identified
    worker_concurrency: int = 4

    # --- knowledge / RAG ---
    qdrant_url: str = "http://localhost:6333"
    knowledge_dir: str = "../knowledge"
    embedding_model: str = "BAAI/bge-small-en-v1.5"
    reranker_model: str = "Xenova/ms-marco-MiniLM-L-6-v2"
    embedding_backend: Literal["fastembed", "hashing"] = "fastembed"
    # Measured on the demo corpus (docs/evaluation/retrieval.md): reranking added ~0.4 s per query for no
    # recall gain, so agents use plain hybrid retrieval unless this says otherwise.
    knowledge_mode: Literal["dense", "bm25", "hybrid", "hybrid_rerank"] = "hybrid"

    # --- Sentinel (anomaly detection) ---
    sentinel_interval_s: int = 30
    sentinel_lookback_minutes: int = 90
    sentinel_step_s: int = 15
    sentinel_threshold: float = 4.0
    sentinel_persistence: int = 3
    # Use the MLflow registry's champion detection config (aegis-sentinel-config@champion) when MLFLOW_TRACKING_URI
    # is set; falls back to sentinel_threshold/persistence when there is none or it is unusable.
    sentinel_use_registry: bool = False
    sentinel_resolve_after_s: int = 300

    # --- OpenTelemetry (AEGIS observing itself) ---
    otel_endpoint: str | None = None

    @model_validator(mode="after")
    def _refuse_dev_secrets_in_prod(self) -> Settings:
        if self.env is Environment.PROD:
            insecure = {
                "AEGIS_JWT_SECRET": self.jwt_secret.get_secret_value() == _DEV_JWT_SECRET,
                "AEGIS_ALERT_WEBHOOK_SECRET": self.alert_webhook_secret.get_secret_value()
                == _DEV_WEBHOOK_SECRET,
                "AEGIS_WARDEN_TOKEN": self.warden_token.get_secret_value() == _DEV_WARDEN_TOKEN,
            }
            bad = [k for k, v in insecure.items() if v]
            if bad:
                raise ValueError(f"Refusing to start in prod with development secrets: {', '.join(bad)}")
            if len(self.jwt_secret.get_secret_value()) < 32:
                raise ValueError("AEGIS_JWT_SECRET must be at least 32 characters in prod")
        return self

    def budget_for(self, severity: str) -> int:
        return {
            "sev1": self.budget_tokens_sev1,
            "sev2": self.budget_tokens_sev2,
            "sev3": self.budget_tokens_sev3,
        }.get(severity, self.budget_tokens_sev4)


@lru_cache
def get_settings() -> Settings:
    return Settings()
