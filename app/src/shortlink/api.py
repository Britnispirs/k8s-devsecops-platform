"""FastAPI HTTP service for ShortLink."""

import logging
import time
import uuid
from collections.abc import AsyncIterator, Callable
from contextlib import asynccontextmanager
from datetime import UTC, datetime

from fastapi import FastAPI, HTTPException, Query, Request, Response, status
from fastapi.responses import JSONResponse, RedirectResponse
from prometheus_client import CONTENT_TYPE_LATEST, generate_latest
from pydantic import BaseModel, Field

from shortlink.config import Settings, get_settings
from shortlink.db import (
    ClickQueue,
    DuplicateCodeError,
    LinkRecord,
    LinkStore,
    PostgresLinkStore,
    RedisClickQueue,
)
from shortlink.logging_setup import configure_logging, request_id_var
from shortlink.metrics import (
    HTTP_REQUEST_DURATION_SECONDS,
    HTTP_REQUESTS_TOTAL,
    LINKS_CREATED_TOTAL,
    QUEUE_ENQUEUE_ERRORS_TOTAL,
    REDIRECTS_TOTAL,
)
from shortlink.service import (
    ValidationError,
    generate_short_code,
    hash_client_ip,
    validate_custom_code,
    validate_target_url,
)

logger = logging.getLogger(__name__)
SKIP_LOG_PATHS = frozenset({"/healthz", "/readyz", "/metrics"})


class CreateLinkRequest(BaseModel):
    url: str = Field(..., description="Destination http/https URL")
    custom_code: str | None = Field(default=None, description="Optional custom short code")
    expires_at: datetime | None = Field(default=None, description="Optional UTC expiration time")


class LinkResponse(BaseModel):
    code: str
    short_url: str
    target_url: str
    created_at: datetime
    expires_at: datetime | None
    click_count: int


class LinkStatsResponse(LinkResponse):
    clicks_last_24h: int


def _to_link_response(record: LinkRecord, base_url: str) -> LinkResponse:
    return LinkResponse(
        code=record.code,
        short_url=f"{base_url.rstrip('/')}/{record.code}",
        target_url=record.target_url,
        created_at=record.created_at,
        expires_at=record.expires_at,
        click_count=record.click_count,
    )


def _route_label(request: Request) -> str:
    route = request.scope.get("route")
    path = getattr(route, "path", None)
    if isinstance(path, str):
        return path
    return "unmatched"


def create_app(
    settings: Settings | None = None,
    store: LinkStore | None = None,
    queue: ClickQueue | None = None,
) -> FastAPI:
    cfg = settings or get_settings()
    configure_logging(cfg.log_level)

    owns_store = store is None
    owns_queue = queue is None

    @asynccontextmanager
    async def lifespan(app: FastAPI) -> AsyncIterator[None]:
        app.state.store = store or PostgresLinkStore(
            cfg.database_url,
            min_size=cfg.db_pool_min_size,
            max_size=cfg.db_pool_max_size,
        )
        app.state.queue = queue or RedisClickQueue(cfg.redis_url, cfg.redis_queue_key)
        logger.info("ShortLink API started", extra={"extra_fields": {"env": cfg.app_env}})
        try:
            yield
        finally:
            if owns_store and isinstance(app.state.store, PostgresLinkStore):
                app.state.store.close()
            if owns_queue and isinstance(app.state.queue, RedisClickQueue):
                app.state.queue.close()
            logger.info("ShortLink API stopped")

    app = FastAPI(
        title="ShortLink API",
        version="0.1.0",
        docs_url="/docs" if cfg.enable_docs else None,
        redoc_url="/redoc" if cfg.enable_docs else None,
        openapi_url="/openapi.json" if cfg.enable_docs else None,
        lifespan=lifespan,
    )

    @app.middleware("http")
    async def observability_and_security_headers(
        request: Request,
        call_next: Callable[[Request], object],
    ) -> Response:
        req_id = request.headers.get("X-Request-ID") or uuid.uuid4().hex
        token = request_id_var.set(req_id)
        started = time.perf_counter()
        try:
            response = await call_next(request)  # type: ignore[misc]
        except Exception:
            duration = time.perf_counter() - started
            HTTP_REQUESTS_TOTAL.labels(
                method=request.method,
                route=_route_label(request),
                status="500",
            ).inc()
            HTTP_REQUEST_DURATION_SECONDS.labels(
                method=request.method,
                route=_route_label(request),
            ).observe(duration)
            logger.exception("Unhandled API error")
            request_id_var.reset(token)
            raise

        duration = time.perf_counter() - started
        route = _route_label(request)
        HTTP_REQUESTS_TOTAL.labels(
            method=request.method,
            route=route,
            status=str(response.status_code),
        ).inc()
        HTTP_REQUEST_DURATION_SECONDS.labels(method=request.method, route=route).observe(duration)

        response.headers["X-Request-ID"] = req_id
        response.headers["X-Content-Type-Options"] = "nosniff"
        response.headers["X-Frame-Options"] = "DENY"
        response.headers["Referrer-Policy"] = "no-referrer"
        response.headers["Permissions-Policy"] = "geolocation=(), microphone=(), camera=()"

        if request.url.path not in SKIP_LOG_PATHS:
            logger.info(
                "HTTP request",
                extra={
                    "extra_fields": {
                        "method": request.method,
                        "route": route,
                        "status": response.status_code,
                        "duration_ms": round(duration * 1000, 2),
                    }
                },
            )
        request_id_var.reset(token)
        return response

    @app.get("/healthz", tags=["probes"])
    def healthz() -> dict[str, str]:
        return {"status": "ok"}

    @app.get("/readyz", tags=["probes"])
    def readyz(request: Request) -> JSONResponse:
        db_ok = request.app.state.store.ping()
        redis_ok = request.app.state.queue.ping()
        healthy = db_ok and redis_ok
        return JSONResponse(
            status_code=status.HTTP_200_OK if healthy else status.HTTP_503_SERVICE_UNAVAILABLE,
            content={
                "status": "ready" if healthy else "degraded",
                "checks": {"postgres": db_ok, "redis": redis_ok},
            },
        )

    @app.get("/metrics", include_in_schema=False)
    def metrics() -> Response:
        return Response(content=generate_latest(), media_type=CONTENT_TYPE_LATEST)

    @app.post(
        "/api/v1/links",
        response_model=LinkResponse,
        status_code=status.HTTP_201_CREATED,
        tags=["links"],
    )
    def create_link(payload: CreateLinkRequest, request: Request) -> LinkResponse:
        try:
            target_url = validate_target_url(payload.url, max_length=cfg.max_url_length)
            custom = (
                validate_custom_code(payload.custom_code)
                if payload.custom_code is not None
                else None
            )
        except ValidationError as exc:
            raise HTTPException(
                status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
                detail=str(exc),
            ) from exc

        expires_at = payload.expires_at
        if expires_at is not None:
            if expires_at.tzinfo is None:
                expires_at = expires_at.replace(tzinfo=UTC)
            if expires_at <= datetime.now(UTC):
                raise HTTPException(
                    status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
                    detail="expires_at must be in the future.",
                )

        link_store: LinkStore = request.app.state.store
        if custom is not None:
            try:
                record = link_store.create_link(custom, target_url, expires_at)
            except DuplicateCodeError as exc:
                raise HTTPException(
                    status_code=status.HTTP_409_CONFLICT,
                    detail=str(exc),
                ) from exc
            LINKS_CREATED_TOTAL.inc()
            return _to_link_response(record, cfg.public_base_url)

        for _ in range(5):
            code = generate_short_code(cfg.code_length)
            try:
                record = link_store.create_link(code, target_url, expires_at)
                LINKS_CREATED_TOTAL.inc()
                return _to_link_response(record, cfg.public_base_url)
            except DuplicateCodeError:
                continue

        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="Could not allocate a unique short code; retry.",
        )

    @app.get("/api/v1/links", response_model=list[LinkResponse], tags=["links"])
    def list_links(
        request: Request,
        limit: int = Query(default=20, ge=1, le=100),
        offset: int = Query(default=0, ge=0),
    ) -> list[LinkResponse]:
        records = request.app.state.store.list_links(limit=limit, offset=offset)
        return [_to_link_response(record, cfg.public_base_url) for record in records]

    @app.get("/api/v1/links/{code}/stats", response_model=LinkStatsResponse, tags=["links"])
    def link_stats(code: str, request: Request) -> LinkStatsResponse:
        stats = request.app.state.store.get_stats(code)
        if stats is None:
            raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Link not found.")
        base = _to_link_response(stats.link, cfg.public_base_url)
        return LinkStatsResponse(**base.model_dump(), clicks_last_24h=stats.clicks_last_24h)

    @app.delete("/api/v1/links/{code}", status_code=status.HTTP_204_NO_CONTENT, tags=["links"])
    def delete_link(code: str, request: Request) -> Response:
        deleted = request.app.state.store.delete_link(code)
        if not deleted:
            raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Link not found.")
        return Response(status_code=status.HTTP_204_NO_CONTENT)

    @app.get("/{code}", tags=["redirect"])
    def redirect(code: str, request: Request) -> RedirectResponse:
        record = request.app.state.store.get_link(code)
        if record is None:
            REDIRECTS_TOTAL.labels(outcome="not_found").inc()
            raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Link not found.")

        if record.expires_at is not None and record.expires_at <= datetime.now(UTC):
            REDIRECTS_TOTAL.labels(outcome="expired").inc()
            raise HTTPException(status_code=status.HTTP_410_GONE, detail="Link has expired.")

        forwarded = request.headers.get("X-Forwarded-For", "")
        client_ip = (
            forwarded.split(",")[0].strip()
            if forwarded
            else (request.client.host if request.client else None)
        )
        event: dict[str, object] = {
            "event_id": str(uuid.uuid4()),
            "code": record.code,
            "clicked_at": datetime.now(UTC).isoformat(),
            "user_agent": request.headers.get("User-Agent", "")[:255],
            "referer": request.headers.get("Referer", "")[:512],
            "ip_hash": hash_client_ip(client_ip, cfg.ip_hash_salt),
            "attempts": 0,
        }
        try:
            request.app.state.queue.enqueue(event)
        except Exception:
            # Fail open for analytics so redirects remain available during Redis hiccups.
            QUEUE_ENQUEUE_ERRORS_TOTAL.inc()
            logger.exception(
                "Failed to enqueue click event",
                extra={"extra_fields": {"code": record.code}},
            )

        REDIRECTS_TOTAL.labels(outcome="redirect").inc()
        return RedirectResponse(url=record.target_url, status_code=status.HTTP_302_FOUND)

    return app


app = create_app()
