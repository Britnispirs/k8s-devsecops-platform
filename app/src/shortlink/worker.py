"""Async click-analytics worker consuming Redis events into PostgreSQL."""

import json
import logging
import signal
import socket
import sys
import threading
import time
from datetime import UTC, datetime
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from types import FrameType

from prometheus_client import CONTENT_TYPE_LATEST, generate_latest

from shortlink.config import Settings, get_settings
from shortlink.db import PostgresLinkStore, RedisClickQueue
from shortlink.logging_setup import configure_logging
from shortlink.metrics import (
    WORKER_DLQ_DEPTH,
    WORKER_EVENTS_PROCESSED_TOTAL,
    WORKER_LAST_LOOP_TIMESTAMP,
    WORKER_QUEUE_DEPTH,
)

logger = logging.getLogger(__name__)


class WorkerState:
    def __init__(self, store: PostgresLinkStore, queue: RedisClickQueue) -> None:
        self.store = store
        self.queue = queue
        self.running = True
        self.last_loop_ts = time.time()


def _start_probe_server(port: int, state: WorkerState) -> ThreadingHTTPServer:
    class ProbeHandler(BaseHTTPRequestHandler):
        def do_GET(self) -> None:  # noqa: N802
            if self.path == "/healthz":
                self._respond(200, b'{"status":"ok"}', "application/json")
            elif self.path == "/readyz":
                fresh = (time.time() - state.last_loop_ts) < 30.0
                db_ok = state.store.ping()
                redis_ok = state.queue.ping()
                ok = fresh and db_ok and redis_ok
                body = json.dumps(
                    {
                        "status": "ready" if ok else "degraded",
                        "checks": {"loop_fresh": fresh, "postgres": db_ok, "redis": redis_ok},
                    }
                ).encode()
                self._respond(200 if ok else 503, body, "application/json")
            elif self.path == "/metrics":
                self._respond(200, generate_latest(), CONTENT_TYPE_LATEST)
            else:
                self._respond(404, b'{"detail":"not found"}', "application/json")

        def _respond(self, code: int, body: bytes, content_type: str) -> None:
            self.send_response(code)
            self.send_header("Content-Type", content_type)
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)

        def log_message(self, format: str, *args: object) -> None:  # noqa: A002
            return

    server = ThreadingHTTPServer(("0.0.0.0", port), ProbeHandler)  # noqa: S104
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    return server


def _process_raw_event(raw: str, store: PostgresLinkStore) -> bool:
    payload = json.loads(raw)
    clicked_at_raw = str(payload["clicked_at"])
    clicked_at = datetime.fromisoformat(clicked_at_raw)
    if clicked_at.tzinfo is None:
        clicked_at = clicked_at.replace(tzinfo=UTC)
    ip_hash_raw = payload.get("ip_hash")
    return store.record_click(
        event_id=str(payload["event_id"]),
        code=str(payload["code"]),
        clicked_at=clicked_at,
        user_agent=str(payload.get("user_agent", "")),
        referer=str(payload.get("referer", "")),
        ip_hash=str(ip_hash_raw) if ip_hash_raw is not None else None,
    )


def _handle_failure(
    raw: str,
    processing_key: str,
    settings: Settings,
    queue: RedisClickQueue,
    error: Exception,
) -> None:
    try:
        payload = json.loads(raw)
        attempts = int(payload.get("attempts", 0)) + 1
        payload["attempts"] = attempts
        payload["last_error"] = str(error)[:256]
        encoded = json.dumps(payload, separators=(",", ":"))
    except Exception:
        queue.client.lpush(settings.redis_dlq_key, raw)
        queue.client.lrem(processing_key, 1, raw)
        WORKER_EVENTS_PROCESSED_TOTAL.labels(outcome="dlq").inc()
        logger.error("Unparseable click event moved to DLQ")
        return

    if attempts >= settings.worker_max_retries:
        queue.client.lpush(settings.redis_dlq_key, encoded)
        WORKER_EVENTS_PROCESSED_TOTAL.labels(outcome="dlq").inc()
        logger.error(
            "Click event exceeded max retries and moved to DLQ",
            extra={"extra_fields": {"attempts": attempts, "error": str(error)}},
        )
    else:
        queue.client.lpush(settings.redis_queue_key, encoded)
        WORKER_EVENTS_PROCESSED_TOTAL.labels(outcome="retried").inc()
        logger.warning(
            "Click event processing failed; requeued",
            extra={"extra_fields": {"attempts": attempts, "error": str(error)}},
        )
    queue.client.lrem(processing_key, 1, raw)


def run_worker(settings: Settings) -> int:
    configure_logging(settings.log_level)
    store = PostgresLinkStore(settings.database_url, min_size=1, max_size=4)
    queue = RedisClickQueue(settings.redis_url, settings.redis_queue_key)
    state = WorkerState(store=store, queue=queue)

    # Per-pod processing key avoids cross-pod interference during rolling updates.
    worker_id = socket.gethostname()
    processing_key = f"{settings.redis_queue_key}:processing:{worker_id}"

    def _stop(signum: int, _frame: FrameType | None) -> None:
        logger.info("Received shutdown signal", extra={"extra_fields": {"signal": signum}})
        state.running = False

    signal.signal(signal.SIGTERM, _stop)
    signal.signal(signal.SIGINT, _stop)

    server = _start_probe_server(settings.worker_metrics_port, state)
    logger.info(
        "ShortLink worker started",
        extra={
            "extra_fields": {
                "worker_id": worker_id,
                "metrics_port": settings.worker_metrics_port,
            }
        },
    )

    try:
        while state.running:
            now = time.time()
            state.last_loop_ts = now
            WORKER_LAST_LOOP_TIMESTAMP.set(now)

            try:
                WORKER_QUEUE_DEPTH.set(queue.client.llen(settings.redis_queue_key))
                WORKER_DLQ_DEPTH.set(queue.client.llen(settings.redis_dlq_key))
                raw = queue.client.blmove(
                    settings.redis_queue_key,
                    processing_key,
                    timeout=settings.worker_poll_timeout_s,
                    src="RIGHT",
                    dest="LEFT",
                )
            except Exception as exc:
                logger.warning(
                    "Redis poll failed; backing off",
                    extra={"extra_fields": {"error": str(exc)}},
                )
                time.sleep(1)
                continue

            if not raw:
                continue

            try:
                inserted = _process_raw_event(str(raw), store)
                queue.client.lrem(processing_key, 1, raw)
                outcome = "inserted" if inserted else "duplicate_or_missing"
                WORKER_EVENTS_PROCESSED_TOTAL.labels(outcome=outcome).inc()
            except Exception as exc:
                _handle_failure(str(raw), processing_key, settings, queue, exc)
    finally:
        server.shutdown()
        server.server_close()
        queue.close()
        store.close()
        logger.info("ShortLink worker stopped gracefully")
    return 0


def main() -> int:
    return run_worker(get_settings())


if __name__ == "__main__":
    sys.exit(main())
