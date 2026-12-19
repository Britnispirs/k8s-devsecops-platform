"""Pure domain validation and utility functions."""

import hashlib
import re
import secrets
import string
from urllib.parse import urlsplit, urlunsplit

BASE62_ALPHABET = string.ascii_letters + string.digits
CUSTOM_CODE_RE = re.compile(r"^[a-zA-Z0-9_-]{3,32}$")
CONTROL_CHAR_RE = re.compile(r"[\x00-\x1f\x7f]")

RESERVED_CODES = frozenset(
    {
        "api",
        "docs",
        "healthz",
        "readyz",
        "metrics",
        "redoc",
        "openapi.json",
        "favicon.ico",
    }
)


class ValidationError(ValueError):
    """Raised when a URL or custom short code fails validation."""


def generate_short_code(length: int = 7) -> str:
    """Generate a cryptographically random base62 short code."""
    if length < 4 or length > 32:
        raise ValidationError("Short code length must be between 4 and 32 characters.")
    return "".join(secrets.choice(BASE62_ALPHABET) for _ in range(length))


def validate_custom_code(code: str) -> str:
    """Validate a caller-supplied custom short code."""
    cleaned = code.strip()
    if cleaned.lower() in RESERVED_CODES:
        raise ValidationError(f"Short code '{cleaned}' is reserved.")
    if not CUSTOM_CODE_RE.fullmatch(cleaned):
        raise ValidationError(
            "Custom code must be 3-32 characters matching [a-zA-Z0-9_-]."
        )
    return cleaned


def validate_target_url(raw_url: str, max_length: int = 2048) -> str:
    """Validate and normalize a redirect destination URL.

    Blocks non-HTTP(S) schemes (e.g. javascript:, data:, file:), control chars,
    missing hostnames, and embedded userinfo credentials.
    """
    cleaned = raw_url.strip()
    if not cleaned:
        raise ValidationError("URL must not be empty.")
    if len(cleaned) > max_length:
        raise ValidationError(f"URL exceeds maximum length of {max_length} characters.")
    if CONTROL_CHAR_RE.search(cleaned):
        raise ValidationError("URL must not contain control characters.")

    parsed = urlsplit(cleaned)
    scheme = parsed.scheme.lower()
    if scheme not in {"http", "https"}:
        raise ValidationError("Only http and https URLs are allowed.")
    if not parsed.hostname or any(ch.isspace() for ch in parsed.netloc):
        raise ValidationError("URL must include a valid hostname.")
    if parsed.username is not None or parsed.password is not None:
        raise ValidationError("URLs containing embedded credentials are not allowed.")

    return urlunsplit((scheme, parsed.netloc, parsed.path, parsed.query, parsed.fragment))


def hash_client_ip(ip: str | None, salt: str) -> str | None:
    """Return a salted SHA-256 prefix so raw client IPs are never persisted."""
    if not ip:
        return None
    digest = hashlib.sha256(f"{salt}:{ip}".encode()).hexdigest()
    return digest[:16]
