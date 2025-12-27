"""Application configuration.

This module centralizes the loading of environment variables and exposes
configuration values to the rest of the application.  We avoid hard‑coded
defaults whenever practical, instead relying on sane fallbacks that are
overridden via environment variables.  In particular the database URL
and webhook secret must be provided at runtime.  The readiness probe
will fail until both the database is reachable and the secret is set.
"""

from __future__ import annotations

import os
import logging


class Settings:
    """Container for application settings.

    Attributes
    ----------
    database_url: str
        SQLAlchemy style URL pointing at a SQLite database.  The path
        portion is extracted at runtime and passed directly to the
        built‑in sqlite3 module.  Defaults to ``sqlite:///./app.db``.
    webhook_secret: str | None
        Shared secret used to verify incoming webhook requests.  If this
        value is unset the application will refuse to mark itself as
        ready and the webhook endpoint will always return 503.
    log_level: str
        The minimum severity for log messages.  Accepts standard
        ``logging`` levels such as ``INFO`` or ``DEBUG``.  Defaults to
        ``INFO``.
    """

    def __init__(self) -> None:
        self.database_url: str = os.environ.get("DATABASE_URL", "sqlite:///./app.db")
        # Empty strings are treated as missing
        secret = os.environ.get("WEBHOOK_SECRET")
        self.webhook_secret: str | None = secret if secret else None
        self.log_level: str = os.environ.get("LOG_LEVEL", "INFO").upper()

    @property
    def db_path(self) -> str:
        """Return the filesystem path for the SQLite database.

        ``DATABASE_URL`` may be provided in several forms:

        - ``sqlite:///relative.db`` resolves to ``relative.db`` (relative
          to the current working directory).
        - ``sqlite:///./relative.db`` resolves to ``./relative.db``.
        - ``sqlite:////absolute.db`` resolves to ``/absolute.db`` (an
          absolute path).

        The implementation avoids ``urlparse`` because it treats
        ``sqlite:///./foo.db`` as having a path of ``/./foo.db`` which
        normalises to an absolute path.  Instead we strip the
        ``sqlite:///`` prefix manually and preserve the remainder
        verbatim.
        """
        url = self.database_url
        prefix = "sqlite:///"
        if url.startswith(prefix):
            path = url[len(prefix) :]
        elif url.startswith("sqlite://"):
            # Support four leading slashes (sqlite:////absolute)
            path = url[len("sqlite://") :]
        else:
            # Not a URL; return as given
            path = url
        # If the path begins with "//" then collapse to a single slash
        if path.startswith("//"):
            path = path[1:]
        return path


def configure_logging(level: str) -> logging.Logger:
    """Configure a JSON logger for the application.

    FastAPI and Uvicorn will emit logs through the standard logging
    package.  In this assignment we require one JSON document per line
    containing certain keys.  A ``python-json-logger`` formatter is
    attached to the root app logger and the level is taken from the
    provided configuration.

    Parameters
    ----------
    level: str
        The minimum log level to emit.

    Returns
    -------
    logging.Logger
        Configured logger instance.
    """
    import sys
    from pythonjsonlogger import jsonlogger

    logger = logging.getLogger("lyftr_app")
    if logger.handlers:
        # Avoid adding multiple handlers if configure_logging is called
        # repeatedly (e.g. during testing).
        return logger
    handler = logging.StreamHandler(stream=sys.stdout)
    formatter = jsonlogger.JsonFormatter()  # rely on default key mapping
    handler.setFormatter(formatter)
    logger.addHandler(handler)
    try:
        logger.setLevel(getattr(logging, level))
    except Exception:
        logger.setLevel(logging.INFO)
    logger.propagate = False
    return logger


settings = Settings()
logger = configure_logging(settings.log_level)