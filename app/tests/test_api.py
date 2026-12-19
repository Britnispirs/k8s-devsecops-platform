from datetime import UTC, datetime, timedelta

from fastapi.testclient import TestClient

from shortlink.api import create_app
from shortlink.config import Settings
from shortlink.db import DuplicateCodeError, LinkRecord, LinkStats


class FakeStore:
    def __init__(self, healthy: bool = True) -> None:
        self.healthy = healthy
        self.links: dict[str, LinkRecord] = {}

    def ping(self) -> bool:
        return self.healthy

    def create_link(
        self, code: str, target_url: str, expires_at: datetime | None
    ) -> LinkRecord:
        if code in self.links:
            raise DuplicateCodeError(f"Short code '{code}' already exists.")
        record = LinkRecord(
            code=code,
            target_url=target_url,
            created_at=datetime.now(UTC),
            expires_at=expires_at,
            click_count=0,
        )
        self.links[code] = record
        return record

    def get_link(self, code: str) -> LinkRecord | None:
        return self.links.get(code)

    def list_links(self, limit: int, offset: int) -> list[LinkRecord]:
        items = list(self.links.values())
        return items[offset : offset + limit]

    def get_stats(self, code: str) -> LinkStats | None:
        record = self.links.get(code)
        if not record:
            return None
        return LinkStats(link=record, clicks_last_24h=record.click_count)

    def delete_link(self, code: str) -> bool:
        return self.links.pop(code, None) is not None

    def record_click(
        self,
        event_id: str,
        code: str,
        clicked_at: datetime,
        user_agent: str,
        referer: str,
        ip_hash: str | None,
    ) -> bool:
        del event_id, clicked_at, user_agent, referer, ip_hash
        record = self.links.get(code)
        if not record:
            return False
        self.links[code] = LinkRecord(
            code=record.code,
            target_url=record.target_url,
            created_at=record.created_at,
            expires_at=record.expires_at,
            click_count=record.click_count + 1,
        )
        return True


class FakeQueue:
    def __init__(self, healthy: bool = True, fail_enqueue: bool = False) -> None:
        self.healthy = healthy
        self.fail_enqueue = fail_enqueue
        self.events: list[dict[str, object]] = []

    def ping(self) -> bool:
        return self.healthy

    def enqueue(self, payload: dict[str, object]) -> None:
        if self.fail_enqueue:
            raise RuntimeError("redis down")
        self.events.append(payload)


def _make_client(
    store: FakeStore | None = None,
    queue: FakeQueue | None = None,
) -> tuple[TestClient, FakeStore, FakeQueue]:
    fake_store = store or FakeStore()
    fake_queue = queue or FakeQueue()
    settings = Settings(APP_ENV="test", PUBLIC_BASE_URL="https://sho.rt", ENABLE_DOCS=False)
    app = create_app(settings=settings, store=fake_store, queue=fake_queue)
    return TestClient(app), fake_store, fake_queue


def test_health_and_readiness_probes() -> None:
    client, store, queue = _make_client()
    with client:
        assert client.get("/healthz").status_code == 200
        r = client.get("/readyz")
        assert r.status_code == 200
        assert r.json()["status"] == "ready"

        store.healthy = False
        assert client.get("/readyz").status_code == 503
        store.healthy = True
        queue.healthy = False
        assert client.get("/readyz").status_code == 503


def test_create_redirect_stats_delete_flow() -> None:
    client, _, queue = _make_client()
    with client:
        created = client.post(
            "/api/v1/links",
            json={"url": "https://kubernetes.io/docs/", "custom_code": "k8s-docs"},
        )
        assert created.status_code == 201
        assert created.json()["short_url"] == "https://sho.rt/k8s-docs"
        assert created.headers["X-Content-Type-Options"] == "nosniff"
        assert created.headers["X-Frame-Options"] == "DENY"

        conflict = client.post(
            "/api/v1/links",
            json={"url": "https://kubernetes.io/", "custom_code": "k8s-docs"},
        )
        assert conflict.status_code == 409

        redirect = client.get(
            "/k8s-docs",
            follow_redirects=False,
            headers={"User-Agent": "pytest-agent", "X-Forwarded-For": "203.0.113.10"},
        )
        assert redirect.status_code == 302
        assert redirect.headers["location"] == "https://kubernetes.io/docs/"
        assert len(queue.events) == 1
        assert queue.events[0]["code"] == "k8s-docs"
        assert "203.0.113.10" not in str(queue.events[0])

        stats = client.get("/api/v1/links/k8s-docs/stats")
        assert stats.status_code == 200

        deleted = client.delete("/api/v1/links/k8s-docs")
        assert deleted.status_code == 204
        assert client.get("/k8s-docs", follow_redirects=False).status_code == 404


def test_redirect_fails_open_when_queue_unavailable() -> None:
    client, _, _ = _make_client(queue=FakeQueue(fail_enqueue=True))
    with client:
        created = client.post("/api/v1/links", json={"url": "https://example.org"})
        code = created.json()["code"]
        resp = client.get(f"/{code}", follow_redirects=False)
        assert resp.status_code == 302
        assert resp.headers["location"] == "https://example.org"


def test_expired_link_returns_410() -> None:
    client, store, _ = _make_client()
    store.links["old"] = LinkRecord(
        code="old",
        target_url="https://example.com",
        created_at=datetime.now(UTC) - timedelta(days=2),
        expires_at=datetime.now(UTC) - timedelta(minutes=1),
        click_count=0,
    )
    with client:
        assert client.get("/old", follow_redirects=False).status_code == 410


def test_metrics_endpoint_exposes_custom_series() -> None:
    client, _, _ = _make_client()
    with client:
        resp = client.get("/metrics")
        assert resp.status_code == 200
        assert "shortlink_http_requests_total" in resp.text
        assert "shortlink_redirects_total" in resp.text


def test_rejects_javascript_scheme() -> None:
    client, _, _ = _make_client()
    with client:
        resp = client.post("/api/v1/links", json={"url": "javascript:alert(1)"})
        assert resp.status_code == 422
