"""PostgreSQL repository and Redis click-event queue implementations."""

import json
from dataclasses import dataclass
from datetime import UTC, datetime
from typing import Protocol

import psycopg
import redis
from psycopg.rows import dict_row
from psycopg_pool import ConnectionPool

SCHEMA_SQL = """
CREATE TABLE IF NOT EXISTS links (
    id BIGSERIAL PRIMARY KEY,
    code VARCHAR(32) NOT NULL UNIQUE,
    target_url TEXT NOT NULL,
    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    expires_at TIMESTAMPTZ NULL,
    click_count BIGINT NOT NULL DEFAULT 0
);

CREATE TABLE IF NOT EXISTS click_events (
    id BIGSERIAL PRIMARY KEY,
    event_id UUID NOT NULL UNIQUE,
    code VARCHAR(32) NOT NULL REFERENCES links(code) ON DELETE CASCADE,
    clicked_at TIMESTAMPTZ NOT NULL,
    user_agent VARCHAR(255) NOT NULL DEFAULT '',
    referer VARCHAR(512) NOT NULL DEFAULT '',
    ip_hash VARCHAR(32) NULL
);

CREATE INDEX IF NOT EXISTS idx_click_events_code_clicked_at
    ON click_events (code, clicked_at DESC);
"""


class DuplicateCodeError(Exception):
    """Raised when attempting to insert a short code that already exists."""


@dataclass(frozen=True)
class LinkRecord:
    code: str
    target_url: str
    created_at: datetime
    expires_at: datetime | None
    click_count: int


@dataclass(frozen=True)
class LinkStats:
    link: LinkRecord
    clicks_last_24h: int


class LinkStore(Protocol):
    def ping(self) -> bool: ...
    def create_link(
        self, code: str, target_url: str, expires_at: datetime | None
    ) -> LinkRecord: ...
    def get_link(self, code: str) -> LinkRecord | None: ...
    def list_links(self, limit: int, offset: int) -> list[LinkRecord]: ...
    def get_stats(self, code: str) -> LinkStats | None: ...
    def delete_link(self, code: str) -> bool: ...
    def record_click(
        self,
        event_id: str,
        code: str,
        clicked_at: datetime,
        user_agent: str,
        referer: str,
        ip_hash: str | None,
    ) -> bool: ...


class ClickQueue(Protocol):
    def ping(self) -> bool: ...
    def enqueue(self, payload: dict[str, object]) -> None: ...


class PostgresLinkStore:
    """Thread-safe PostgreSQL store backed by a psycopg connection pool."""

    def __init__(self, database_url: str, min_size: int = 1, max_size: int = 8) -> None:
        self._pool = ConnectionPool(
            conninfo=database_url,
            min_size=min_size,
            max_size=max_size,
            open=True,
            kwargs={"row_factory": dict_row, "connect_timeout": 3},
        )

    def close(self) -> None:
        self._pool.close()

    def ping(self) -> bool:
        try:
            with self._pool.connection() as conn:
                conn.execute("SELECT 1")
            return True
        except Exception:
            return False

    def create_link(
        self, code: str, target_url: str, expires_at: datetime | None
    ) -> LinkRecord:
        try:
            with self._pool.connection() as conn:
                row = conn.execute(
                    """
                    INSERT INTO links (code, target_url, expires_at)
                    VALUES (%s, %s, %s)
                    RETURNING code, target_url, created_at, expires_at, click_count
                    """,
                    (code, target_url, expires_at),
                ).fetchone()
                conn.commit()
        except psycopg.errors.UniqueViolation as exc:
            raise DuplicateCodeError(f"Short code '{code}' already exists.") from exc
        assert row is not None
        return _row_to_link(row)

    def get_link(self, code: str) -> LinkRecord | None:
        with self._pool.connection() as conn:
            row = conn.execute(
                """
                SELECT code, target_url, created_at, expires_at, click_count
                FROM links
                WHERE code = %s
                """,
                (code,),
            ).fetchone()
        return _row_to_link(row) if row else None

    def list_links(self, limit: int, offset: int) -> list[LinkRecord]:
        with self._pool.connection() as conn:
            rows = conn.execute(
                """
                SELECT code, target_url, created_at, expires_at, click_count
                FROM links
                ORDER BY created_at DESC
                LIMIT %s OFFSET %s
                """,
                (limit, offset),
            ).fetchall()
        return [_row_to_link(row) for row in rows]

    def get_stats(self, code: str) -> LinkStats | None:
        with self._pool.connection() as conn:
            row = conn.execute(
                """
                SELECT
                    l.code,
                    l.target_url,
                    l.created_at,
                    l.expires_at,
                    l.click_count,
                    COUNT(e.id) FILTER (
                        WHERE e.clicked_at >= NOW() - INTERVAL '24 hours'
                    ) AS clicks_last_24h
                FROM links l
                LEFT JOIN click_events e ON e.code = l.code
                WHERE l.code = %s
                GROUP BY l.id
                """,
                (code,),
            ).fetchone()
        if not row:
            return None
        return LinkStats(link=_row_to_link(row), clicks_last_24h=int(row["clicks_last_24h"]))

    def delete_link(self, code: str) -> bool:
        with self._pool.connection() as conn:
            cur = conn.execute("DELETE FROM links WHERE code = %s", (code,))
            conn.commit()
            return cur.rowcount > 0

    def record_click(
        self,
        event_id: str,
        code: str,
        clicked_at: datetime,
        user_agent: str,
        referer: str,
        ip_hash: str | None,
    ) -> bool:
        """Persist a click idempotently and increment the aggregate counter once."""
        with self._pool.connection() as conn:
            exists = conn.execute("SELECT 1 FROM links WHERE code = %s", (code,)).fetchone()
            if not exists:
                return False
            inserted = conn.execute(
                """
                INSERT INTO click_events (event_id, code, clicked_at, user_agent, referer, ip_hash)
                VALUES (%s, %s, %s, %s, %s, %s)
                ON CONFLICT (event_id) DO NOTHING
                RETURNING id
                """,
                (event_id, code, clicked_at, user_agent[:255], referer[:512], ip_hash),
            ).fetchone()
            if inserted is None:
                conn.commit()
                return False
            conn.execute(
                "UPDATE links SET click_count = click_count + 1 WHERE code = %s",
                (code,),
            )
            conn.commit()
            return True


class RedisClickQueue:
    """Thin Redis list producer for asynchronous click-event ingestion."""

    def __init__(self, redis_url: str, queue_key: str) -> None:
        self._client = redis.from_url(
            redis_url,
            decode_responses=True,
            socket_connect_timeout=2,
            socket_timeout=2,
        )
        self._queue_key = queue_key

    @property
    def client(self) -> redis.Redis:
        return self._client

    def close(self) -> None:
        self._client.close()

    def ping(self) -> bool:
        try:
            return bool(self._client.ping())
        except Exception:
            return False

    def enqueue(self, payload: dict[str, object]) -> None:
        self._client.lpush(self._queue_key, json.dumps(payload, separators=(",", ":")))


def run_migrations(database_url: str) -> None:
    """Apply idempotent schema DDL to PostgreSQL."""
    with psycopg.connect(database_url, connect_timeout=5) as conn:
        conn.execute(SCHEMA_SQL)
        conn.commit()


def _row_to_link(row: dict[str, object]) -> LinkRecord:
    created = row["created_at"]
    expires = row["expires_at"]
    return LinkRecord(
        code=str(row["code"]),
        target_url=str(row["target_url"]),
        created_at=created if isinstance(created, datetime) else datetime.now(UTC),
        expires_at=expires if isinstance(expires, datetime) else None,
        click_count=int(row["click_count"]),  # type: ignore[arg-type]
    )
