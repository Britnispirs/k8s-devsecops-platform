"""Prometheus metrics definitions for API and worker."""

from prometheus_client import Counter, Gauge, Histogram

HTTP_REQUESTS_TOTAL = Counter(
    "shortlink_http_requests_total",
    "Total HTTP requests handled by the ShortLink API",
    ["method", "route", "status"],
)

HTTP_REQUEST_DURATION_SECONDS = Histogram(
    "shortlink_http_request_duration_seconds",
    "HTTP request latency in seconds",
    ["method", "route"],
    buckets=(0.005, 0.01, 0.025, 0.05, 0.1, 0.25, 0.5, 1.0, 2.5, 5.0),
)

LINKS_CREATED_TOTAL = Counter(
    "shortlink_links_created_total",
    "Total short links created",
)

REDIRECTS_TOTAL = Counter(
    "shortlink_redirects_total",
    "Total redirect lookups",
    ["outcome"],
)

QUEUE_ENQUEUE_ERRORS_TOTAL = Counter(
    "shortlink_queue_enqueue_errors_total",
    "Total failures while enqueueing click events into Redis",
)

WORKER_EVENTS_PROCESSED_TOTAL = Counter(
    "shortlink_worker_events_processed_total",
    "Total click events handled by the worker",
    ["outcome"],
)

WORKER_QUEUE_DEPTH = Gauge(
    "shortlink_worker_queue_depth",
    "Current pending click events in the main Redis queue",
)

WORKER_DLQ_DEPTH = Gauge(
    "shortlink_worker_dlq_depth",
    "Current failed click events in the Redis DLQ",
)

WORKER_LAST_LOOP_TIMESTAMP = Gauge(
    "shortlink_worker_last_loop_timestamp_seconds",
    "Unix timestamp of the last healthy worker poll loop iteration",
)
