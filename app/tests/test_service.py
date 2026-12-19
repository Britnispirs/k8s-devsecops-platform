import pytest

from shortlink.service import (
    ValidationError,
    generate_short_code,
    hash_client_ip,
    validate_custom_code,
    validate_target_url,
)


def test_validate_target_url_accepts_http_and_https() -> None:
    assert validate_target_url("https://example.com/path?a=1#top") == (
        "https://example.com/path?a=1#top"
    )
    assert validate_target_url("HTTP://example.com") == "http://example.com"


@pytest.mark.parametrize(
    "bad_url",
    [
        "",
        "   ",
        "javascript:alert(1)",
        "data:text/html,<script>alert(1)</script>",
        "file:///etc/passwd",
        "https://user:pass@example.com/phish",
        "https://example.com/\r\nInjected: header",
        "https://",
        "https://" + "a" * 3000 + ".com",
    ],
)
def test_validate_target_url_rejects_unsafe_inputs(bad_url: str) -> None:
    with pytest.raises(ValidationError):
        validate_target_url(bad_url)


def test_generate_short_code_length_and_charset() -> None:
    code = generate_short_code(8)
    assert len(code) == 8
    assert code.isalnum()


@pytest.mark.parametrize("reserved", ["api", "healthz", "readyz", "metrics", "DOCS"])
def test_validate_custom_code_blocks_reserved(reserved: str) -> None:
    with pytest.raises(ValidationError):
        validate_custom_code(reserved)


def test_validate_custom_code_accepts_valid() -> None:
    assert validate_custom_code("k8s-demo_1") == "k8s-demo_1"


def test_hash_client_ip_is_deterministic_and_salted() -> None:
    h1 = hash_client_ip("10.0.0.1", "salt-a")
    h2 = hash_client_ip("10.0.0.1", "salt-a")
    h3 = hash_client_ip("10.0.0.1", "salt-b")
    assert h1 is not None and len(h1) == 16
    assert h1 == h2
    assert h1 != h3
    assert hash_client_ip(None, "salt-a") is None
