# syntax=docker/dockerfile:1
# One image, four processes: api, worker, warden, sentinel (selected by the command).
FROM python:3.12-slim AS build
ENV PIP_NO_CACHE_DIR=1 UV_COMPILE_BYTECODE=1 UV_LINK_MODE=copy UV_PYTHON_DOWNLOADS=never
WORKDIR /app
RUN --mount=type=secret,id=extra_ca,required=false \
    if [ -f /run/secrets/extra_ca ]; then export PIP_CERT=/run/secrets/extra_ca; fi; \
    pip install uv==0.11.32
COPY pyproject.toml uv.lock ./
# Optional extra CA (corporate TLS-inspecting proxies): docker build --secret id=extra_ca,src=ca.crt
RUN --mount=type=secret,id=extra_ca,required=false \
    if [ -f /run/secrets/extra_ca ]; then export SSL_CERT_FILE=/run/secrets/extra_ca; fi; \
    uv sync --frozen --no-dev --extra ml --no-install-project
COPY src ./src
COPY alembic.ini ./
COPY migrations ./migrations
RUN --mount=type=secret,id=extra_ca,required=false \
    if [ -f /run/secrets/extra_ca ]; then export SSL_CERT_FILE=/run/secrets/extra_ca; fi; \
    uv sync --frozen --no-dev --extra ml

FROM python:3.12-slim
ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1 PATH="/app/.venv/bin:$PATH" \
    HF_HOME=/data/models FASTEMBED_CACHE_PATH=/data/models MLFLOW_DISABLE_AGENT_HINT=1 \
    MLFLOW_DISABLE_TELEMETRY=true DO_NOT_TRACK=true GIT_PYTHON_REFRESH=quiet
WORKDIR /app
# Apply Debian security updates published after the base image was built (Trivy gate in CI).
RUN apt-get update && apt-get upgrade -y --no-install-recommends && rm -rf /var/lib/apt/lists/*
RUN useradd --uid 10001 --create-home aegis && mkdir -p /data/models && chown -R 10001 /data
COPY --from=build --chown=10001 /app /app
USER 10001
EXPOSE 8000 8100
HEALTHCHECK --interval=15s --timeout=3s --retries=3 CMD python -c "import urllib.request;urllib.request.urlopen('http://127.0.0.1:8000/healthz',timeout=2)" || exit 1
CMD ["aegis", "api", "--host", "0.0.0.0", "--port", "8000"]
