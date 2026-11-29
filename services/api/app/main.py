"""FastAPI application entrypoint."""

from __future__ import annotations

from contextlib import asynccontextmanager

from fastapi import FastAPI, Response
from fastapi.middleware.cors import CORSMiddleware
from loguru import logger
from prometheus_client import CONTENT_TYPE_LATEST, Counter, Histogram, generate_latest

from .config import get_settings
from .audit import AuditMiddleware
from .logging_redaction import install as install_log_redaction
from .routes import get_api_router


install_log_redaction()
settings = get_settings()
mcp_server = None
mcp_transport = None
if settings.mcp_enabled:
    from .memory_mcp import AuthenticatedMCP, create_memory_mcp
    mcp_server = create_memory_mcp(settings)
    mcp_transport = AuthenticatedMCP(mcp_server.streamable_http_app())


@asynccontextmanager
async def lifespan(app):
    logger.info("Starting {} v{}", settings.api_title, settings.api_version)
    try:
        if mcp_server is not None:
            async with mcp_server.session_manager.run():
                yield
        else:
            yield
    finally:
        logger.info("Shutting down {}", settings.api_title)


app = FastAPI(title=settings.api_title, version=settings.api_version, lifespan=lifespan)
app.add_middleware(AuditMiddleware)
app.add_middleware(
    CORSMiddleware,
    allow_origins=settings.cors_allow_origins or ["*"],
    allow_credentials=False,
    allow_methods=["*"],
    allow_headers=["*"],
)


REQUEST_COUNT = Counter(
    "lifelog_request_total",
    "Number of HTTP requests processed",
    ["method", "endpoint", "http_status"],
)
REQUEST_LATENCY = Histogram(
    "lifelog_request_latency_seconds",
    "Latency of HTTP requests",
    ["method", "endpoint"],
)


@app.middleware("http")
async def metrics_middleware(request, call_next):  # pragma: no cover - instrumentation
    endpoint = request.url.path
    method = request.method
    with REQUEST_LATENCY.labels(method=method, endpoint=endpoint).time():
        response = await call_next(request)
    REQUEST_COUNT.labels(method=method, endpoint=endpoint, http_status=response.status_code).inc()
    return response


@app.get("/metrics")
def metrics() -> Response:
    data = generate_latest()
    return Response(data, media_type=CONTENT_TYPE_LATEST)


app.include_router(get_api_router())
if mcp_transport is not None:
    app.mount("/mcp", mcp_transport)
