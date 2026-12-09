"""Meridian — a small e-commerce system used as AEGIS's demo and evaluation target.

One codebase, six roles (selected by MERIDIAN_ROLE):

    gateway  → catalog, orders            catalog  → redis
    orders   → inventory, payments, pg    inventory → pg
    payments → psp-sim                    psp-sim   (simulated external payment provider)

The workload is simulated (k6), the telemetry is real: Prometheus metrics, JSON logs with trace ids,
OpenTelemetry traces. Faults can be injected for the Proving Ground. IMPORTANT: faults never announce
themselves in telemetry — symptoms must look like real failures, or evaluation would be meaningless.
"""

from __future__ import annotations

import asyncio
import hmac
import json
import logging
import os
import random
import sys
import threading
import time
from contextlib import asynccontextmanager, suppress
from dataclasses import fields
from typing import Any

import httpx
from fastapi import FastAPI, Header, HTTPException, Request
from fastapi.responses import JSONResponse, Response
from prometheus_client import CONTENT_TYPE_LATEST, Counter, Gauge, Histogram, generate_latest
from pydantic import BaseModel, Field

from meridian.faults import FaultState, load_faults_from_env

ROLE = os.environ.get("MERIDIAN_ROLE", "gateway")
VERSION = os.environ.get("MERIDIAN_VERSION", "1.0.0")
ADMIN_TOKEN = os.environ.get("MERIDIAN_ADMIN_TOKEN", "")
DB_URL = os.environ.get("MERIDIAN_DB_URL", "postgresql://meridian:meridian@postgres:5432/meridian")
REDIS_URL = os.environ.get("MERIDIAN_REDIS_URL", "redis://redis:6379/1")
DB_POOL_SIZE = int(os.environ.get("MERIDIAN_DB_POOL_SIZE", "5"))
UPSTREAM = {
    "catalog": os.environ.get("MERIDIAN_CATALOG_URL", "http://catalog:8080"),
    "orders": os.environ.get("MERIDIAN_ORDERS_URL", "http://orders:8080"),
    "inventory": os.environ.get("MERIDIAN_INVENTORY_URL", "http://inventory:8080"),
    "payments": os.environ.get("MERIDIAN_PAYMENTS_URL", "http://payments:8080"),
    "psp-sim": os.environ.get("MERIDIAN_PSP_URL", "http://psp-sim:8080"),
}
POD = os.environ.get("HOSTNAME", ROLE)

faults: FaultState = load_faults_from_env()

# ------------------------------------------------------------------ logging (JSON, with trace ids)
_logger = logging.getLogger("meridian")
_logger.setLevel(logging.INFO)
_h = logging.StreamHandler(sys.stdout)
_h.setFormatter(logging.Formatter("%(message)s"))
_logger.addHandler(_h)
_logger.propagate = False


def _trace_ids() -> tuple[str | None, str | None]:
    try:
        from opentelemetry import trace

        ctx = trace.get_current_span().get_span_context()
        if ctx.is_valid:
            return f"{ctx.trace_id:032x}", f"{ctx.span_id:016x}"
    except Exception:  # noqa: BLE001
        pass
    return None, None


def log(level: str, msg: str, **fields: Any) -> None:
    trace_id, span_id = _trace_ids()
    rec = {
        "ts": time.strftime("%Y-%m-%dT%H:%M:%S", time.gmtime()) + f".{int(time.time() * 1000) % 1000:03d}Z",
        "level": level,
        "service": ROLE,
        "version": VERSION,
        "pod": POD,
        "msg": msg,
        **fields,
    }
    if trace_id:
        rec["trace_id"] = trace_id
        rec["span_id"] = span_id
    _logger.info(json.dumps(rec, separators=(",", ":")))


# ------------------------------------------------------------------ metrics (RED + saturation)
REQS = Counter("http_server_requests_total", "HTTP requests", ["service", "route", "method", "code"])
LAT = Histogram(
    "http_server_request_duration_seconds",
    "HTTP request latency",
    ["service", "route"],
    buckets=(0.005, 0.01, 0.025, 0.05, 0.1, 0.25, 0.5, 1, 2.5, 5, 10),
)
CLIENT_ERR = Counter("http_client_errors_total", "Failed calls to dependencies", ["service", "peer", "reason"])
POOL_IN_USE = Gauge("meridian_db_pool_in_use", "DB connections checked out", ["service"])
POOL_SIZE = Gauge("meridian_db_pool_size", "DB pool capacity", ["service"])
BUILD = Gauge("meridian_build_info", "Build information", ["service", "version"])
ORDERS = Counter("meridian_orders_total", "Orders by outcome", ["outcome"])


# ------------------------------------------------------------------ tracing
def setup_tracing(app: FastAPI) -> None:
    endpoint = os.environ.get("OTEL_EXPORTER_OTLP_ENDPOINT")
    if not endpoint:
        return
    from opentelemetry import trace
    from opentelemetry.exporter.otlp.proto.grpc.trace_exporter import OTLPSpanExporter
    from opentelemetry.instrumentation.fastapi import FastAPIInstrumentor
    from opentelemetry.instrumentation.httpx import HTTPXClientInstrumentor
    from opentelemetry.sdk.resources import Resource
    from opentelemetry.sdk.trace import TracerProvider
    from opentelemetry.sdk.trace.export import BatchSpanProcessor

    resource = Resource.create(
        {
            "service.name": ROLE,
            "service.version": VERSION,
            "service.namespace": "meridian",
            "k8s.pod.name": POD,
            "k8s.namespace.name": os.environ.get("POD_NAMESPACE", "meridian"),
        }
    )
    provider = TracerProvider(resource=resource)
    provider.add_span_processor(BatchSpanProcessor(OTLPSpanExporter(endpoint=endpoint, insecure=True)))
    trace.set_tracer_provider(provider)
    FastAPIInstrumentor.instrument_app(app, excluded_urls="healthz,readyz,metrics,admin")
    HTTPXClientInstrumentor().instrument()


# ------------------------------------------------------------------ resources
class Resources:
    http: httpx.AsyncClient
    pool: Any = None
    redis: Any = None
    leaked: list[Any] = []  # noqa: RUF012 - connections deliberately held by the pool-leak fault
    memory_hog: list[bytearray] = []  # noqa: RUF012


res = Resources()


async def _init_db() -> None:
    import asyncpg

    res.pool = await asyncpg.create_pool(DB_URL, min_size=1, max_size=DB_POOL_SIZE, timeout=5)
    POOL_SIZE.labels(ROLE).set(DB_POOL_SIZE)
    async with res.pool.acquire() as c:
        await c.execute(
            """
            CREATE TABLE IF NOT EXISTS stock (sku TEXT PRIMARY KEY, qty INT NOT NULL);
            CREATE TABLE IF NOT EXISTS orders (
              id BIGSERIAL PRIMARY KEY, sku TEXT NOT NULL, qty INT NOT NULL, amount_cents INT NOT NULL,
              status TEXT NOT NULL, created_at TIMESTAMPTZ NOT NULL DEFAULT now());
            """
        )
        await c.execute(
            "INSERT INTO stock (sku, qty) SELECT 'SKU-' || g, 100000 FROM generate_series(1, 50) g "
            "ON CONFLICT DO NOTHING"
        )


async def _acquire_db() -> Any:
    """Acquire a connection; under the pool-leak fault, connections are never returned."""
    try:
        conn = await asyncio.wait_for(res.pool.acquire(), timeout=2.0)
    except TimeoutError as e:
        raise RuntimeError(
            f"timeout acquiring database connection from pool (size={DB_POOL_SIZE}, in_use={DB_POOL_SIZE})"
        ) from e
    POOL_IN_USE.labels(ROLE).set(DB_POOL_SIZE - res.pool.get_idle_size())
    return conn


async def _release_db(conn: Any) -> None:
    if faults.db_pool_leak and random.random() < faults.db_pool_leak:  # noqa: S311
        res.leaked.append(conn)
    else:
        await res.pool.release(conn)
    POOL_IN_USE.labels(ROLE).set(DB_POOL_SIZE - res.pool.get_idle_size())


# ------------------------------------------------------------------ background fault workers
def _cpu_burner() -> None:
    while True:
        load = faults.cpu_burn
        if load <= 0:
            time.sleep(0.5)
            continue
        end = time.perf_counter() + 0.1 * load
        x = 0
        while time.perf_counter() < end:
            x += 1  # busy loop
        time.sleep(0.1 * (1 - load))


async def _memory_leaker() -> None:
    while True:
        await asyncio.sleep(5)
        if faults.memory_leak_mb_per_min > 0:
            res.memory_hog.append(bytearray(int(faults.memory_leak_mb_per_min * 1024 * 1024 / 12)))
            if len(res.memory_hog) % 12 == 0:
                log("WARN", "GC pause exceeded 250ms", heap_objects=len(res.memory_hog) * 1000)


@asynccontextmanager
async def lifespan(app: FastAPI):  # type: ignore[no-untyped-def]
    if faults.crash_on_start:
        log("ERROR", faults.crash_on_start)
        log("ERROR", "startup failed: configuration invalid, exiting with code 1")
        sys.exit(1)
    BUILD.labels(ROLE, VERSION).set(1)
    res.http = httpx.AsyncClient(timeout=httpx.Timeout(3.0, connect=1.0))
    if ROLE in ("orders", "inventory"):
        for attempt in range(30):
            try:
                await _init_db()
                break
            except Exception as e:  # noqa: BLE001
                log("WARN", "database not ready, retrying", error=str(e), attempt=attempt)
                await asyncio.sleep(2)
    if ROLE == "catalog":
        import redis.asyncio as aioredis

        res.redis = aioredis.from_url(REDIS_URL, decode_responses=True)
    threading.Thread(target=_cpu_burner, daemon=True).start()
    leaker = asyncio.create_task(_memory_leaker())
    log("INFO", "service started", pool_size=DB_POOL_SIZE if res.pool else None)
    yield
    leaker.cancel()
    await res.http.aclose()
    if res.pool:
        await res.pool.close()


app = FastAPI(title=f"meridian-{ROLE}", lifespan=lifespan)
setup_tracing(app)


# ------------------------------------------------------------------ middleware: RED metrics + injected errors
@app.middleware("http")
async def red(request: Request, call_next):  # type: ignore[no-untyped-def]
    path = request.url.path
    if path in ("/metrics", "/healthz", "/readyz") or path.startswith("/admin"):
        return await call_next(request)
    route = path
    start = time.perf_counter()
    code = 500
    try:
        if faults.latency_ms:
            await asyncio.sleep(faults.latency_ms / 1000 * random.uniform(0.7, 1.3))  # noqa: S311
        if faults.error_rate and random.random() < faults.error_rate:  # noqa: S311
            raise RuntimeError(faults.error_message or "unhandled exception in request handler")
        response = await call_next(request)
        code = response.status_code
        return response
    except Exception as e:  # noqa: BLE001
        log("ERROR", "request failed", route=route, method=request.method, error=str(e),
            exception=type(e).__name__)
        return JSONResponse({"error": "internal error"}, status_code=500)
    finally:
        dur = time.perf_counter() - start
        REQS.labels(ROLE, route, request.method, str(code)).inc()
        LAT.labels(ROLE, route).observe(dur)
        if code >= 500 or dur > 1.0:
            log("WARN" if code < 500 else "ERROR", "request completed", route=route, status=code,
                duration_ms=round(dur * 1000, 1))


async def call(peer: str, method: str, path: str, **kw: Any) -> Any:
    try:
        r = await res.http.request(method, UPSTREAM[peer] + path, **kw)
    except httpx.TimeoutException as e:
        CLIENT_ERR.labels(ROLE, peer, "timeout").inc()
        raise RuntimeError(f"upstream {peer} timed out after 3000ms") from e
    except httpx.HTTPError as e:
        CLIENT_ERR.labels(ROLE, peer, "connect").inc()
        raise RuntimeError(f"upstream {peer} unreachable: {type(e).__name__}") from e
    if r.status_code >= 500:
        CLIENT_ERR.labels(ROLE, peer, f"http_{r.status_code}").inc()
        raise RuntimeError(f"upstream {peer} returned {r.status_code}")
    return r.json()


# ------------------------------------------------------------------ health / metrics / admin
@app.get("/healthz")
async def healthz() -> dict[str, str]:
    return {"status": "ok", "service": ROLE, "version": VERSION}


@app.get("/readyz")
async def readyz() -> Response:
    if res.pool is not None and res.pool.get_idle_size() == 0 and len(res.leaked) >= DB_POOL_SIZE:
        return JSONResponse({"status": "pool exhausted"}, status_code=503)
    return JSONResponse({"status": "ready"})


@app.get("/metrics")
async def metrics() -> Response:
    return Response(generate_latest(), media_type=CONTENT_TYPE_LATEST)


class FaultPatch(BaseModel):
    error_rate: float | None = Field(default=None, ge=0, le=1)
    error_message: str | None = Field(default=None, max_length=300)
    latency_ms: int | None = Field(default=None, ge=0, le=30_000)
    cpu_burn: float | None = Field(default=None, ge=0, le=1)
    memory_leak_mb_per_min: float | None = Field(default=None, ge=0, le=512)
    db_pool_leak: float | None = Field(default=None, ge=0, le=1)
    reset: bool = False


@app.post("/admin/faults", include_in_schema=False)
async def set_faults(patch: FaultPatch, authorization: str | None = Header(default=None)) -> dict[str, Any]:
    """Runtime fault control for Docker Compose scenarios. Disabled unless MERIDIAN_ADMIN_TOKEN is set."""
    if not ADMIN_TOKEN or not authorization or not hmac.compare_digest(authorization, f"Bearer {ADMIN_TOKEN}"):
        raise HTTPException(status_code=404)
    if patch.reset:
        faults.reset()
        for c in res.leaked:
            with suppress(Exception):
                await res.pool.release(c)
        res.leaked.clear()
        res.memory_hog.clear()
    for k, v in patch.model_dump(exclude={"reset"}, exclude_none=True).items():
        setattr(faults, k, v)
    return {"ok": True}


@app.post("/admin/restart", include_in_schema=False)
async def soft_restart(authorization: str | None = Header(default=None)) -> dict[str, Any]:
    """Compose-mode equivalent of a pod restart: a new process loses everything held in memory, so leaked
    connections and memory are released and runtime-injected faults (transient process state) are gone.
    Faults configured through the environment model a defect in the deployed build and survive a restart,
    just as they would in Kubernetes; only a rollback or a new deployment removes those."""
    if not ADMIN_TOKEN or not authorization or not hmac.compare_digest(authorization, f"Bearer {ADMIN_TOKEN}"):
        raise HTTPException(status_code=404)
    env = load_faults_from_env()
    for f in fields(FaultState):
        setattr(faults, f.name, getattr(env, f.name))
    for c in res.leaked:
        with suppress(Exception):
            await res.pool.release(c)
    res.leaked.clear()
    res.memory_hog.clear()
    log("INFO", "service restarted")
    return {"ok": True}


# ------------------------------------------------------------------ business endpoints
PRODUCTS = [{"sku": f"SKU-{i}", "name": f"Product {i}", "price_cents": 500 + i * 137} for i in range(1, 51)]


class CheckoutIn(BaseModel):
    sku: str = Field(pattern=r"^SKU-\d{1,3}$")
    qty: int = Field(ge=1, le=10)


if ROLE == "gateway":

    @app.get("/api/products")
    async def products() -> Any:
        return await call("catalog", "GET", "/products")

    @app.post("/api/checkout")
    async def checkout(body: CheckoutIn) -> Any:
        return await call("orders", "POST", "/orders", json=body.model_dump())

elif ROLE == "catalog":

    @app.get("/products")
    async def catalog_products() -> Any:
        cached = await res.redis.get("catalog:products")
        if cached:
            return json.loads(cached)
        await asyncio.sleep(0.02)  # simulated database read on cache miss
        await res.redis.set("catalog:products", json.dumps(PRODUCTS), ex=30)
        return PRODUCTS

elif ROLE == "orders":

    @app.post("/orders")
    async def create_order(body: CheckoutIn) -> Any:
        price = next(p["price_cents"] for p in PRODUCTS if p["sku"] == body.sku) if body.sku in {
            p["sku"] for p in PRODUCTS} else 999
        await call("inventory", "POST", "/reserve", json=body.model_dump())
        try:
            await call("payments", "POST", "/charge", json={"amount_cents": price * body.qty})
        except RuntimeError:
            ORDERS.labels("payment_failed").inc()
            raise
        conn = await _acquire_db()
        try:
            oid = await conn.fetchval(
                "INSERT INTO orders (sku, qty, amount_cents, status) VALUES ($1,$2,$3,'paid') RETURNING id",
                body.sku, body.qty, price * body.qty,
            )
        finally:
            await _release_db(conn)
        ORDERS.labels("paid").inc()
        return {"order_id": oid, "status": "paid"}

elif ROLE == "inventory":

    @app.post("/reserve")
    async def reserve(body: CheckoutIn) -> Any:
        conn = await _acquire_db()
        try:
            qty = await conn.fetchval(
                "UPDATE stock SET qty = qty - $2 WHERE sku = $1 AND qty >= $2 RETURNING qty", body.sku, body.qty
            )
        finally:
            await _release_db(conn)
        if qty is None:
            raise HTTPException(status_code=409, detail="insufficient stock")
        return {"reserved": body.qty, "remaining": qty}

elif ROLE == "payments":

    @app.post("/charge")
    async def charge(body: dict[str, Any]) -> Any:
        return await call("psp-sim", "POST", "/authorize", json=body)

elif ROLE == "psp-sim":

    @app.post("/authorize")
    async def authorize(body: dict[str, Any]) -> Any:
        await asyncio.sleep(random.uniform(0.02, 0.06))  # noqa: S311
        return {"authorised": True, "amount_cents": body.get("amount_cents")}
