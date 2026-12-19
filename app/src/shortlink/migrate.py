"""Standalone database migration runner for Kubernetes Job hooks."""

import logging
import sys
import time

from shortlink.config import get_settings
from shortlink.db import run_migrations
from shortlink.logging_setup import configure_logging

logger = logging.getLogger(__name__)


def main() -> int:
    settings = get_settings()
    configure_logging(settings.log_level)

    max_attempts = 10
    for attempt in range(1, max_attempts + 1):
        try:
            logger.info(
                "Applying database migrations",
                extra={"extra_fields": {"attempt": attempt}},
            )
            run_migrations(settings.database_url)
            logger.info("Database migrations completed successfully")
            return 0
        except Exception as exc:
            logger.warning(
                "Migration attempt failed; retrying",
                extra={"extra_fields": {"attempt": attempt, "error": str(exc)}},
            )
            if attempt == max_attempts:
                logger.exception("Database migrations failed permanently")
                return 1
            time.sleep(min(2 * attempt, 10))
    return 1


if __name__ == "__main__":
    sys.exit(main())
