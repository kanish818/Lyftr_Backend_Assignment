"""Structured JSON logging middleware.

This module implements a custom middleware that logs one JSON record
per request.  The resulting log lines include timestamps, status
codes, request IDs, and latencies.  For webhook requests additional
fields (message_id, dup, result) are recorded if present on
``request.state.log_context``.
"""

from __future__ import annotations

import time
import uuid
from datetime import datetime, timezone
from typing import Callable, Optional

from fastapi import Request, Response
from starlette.middleware.base import BaseHTTPMiddleware, RequestResponseEndpoint

from .config import logger
from .metrics import http_requests_total, request_latency_ms


def _utcnow() -> str:
    """Return the current UTC time in ISO‑8601 format with Z suffix."""
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%S.%fZ")


class LoggingMiddleware(BaseHTTPMiddleware):
    """Middleware that logs each request as a JSON object.

    If the application attaches a dictionary to ``request.state.log_context``
    (as the webhook endpoint does) its contents are merged into the
    top‑level log record.
    """

    async def dispatch(
        self, request: Request, call_next: RequestResponseEndpoint
    ) -> Response:
        start = time.monotonic()
        request_id = uuid.uuid4().hex
        status_code: Optional[int] = None
        response: Response
        try:
            response = await call_next(request)
            status_code = response.status_code
        except Exception:
            # Unhandled exceptions propagate after logging
            status_code = 500
            raise
        finally:
            # Compute latency in milliseconds
            latency_ms = (time.monotonic() - start) * 1000.0
            path = request.url.path
            status = str(status_code) if status_code is not None else "500"
            # update metrics
            try:
                http_requests_total.labels(path=path, status=status).inc()
                request_latency_ms.labels(path=path).observe(latency_ms)
            except Exception:
                # Metrics errors should never stop logging
                pass
            # Build log record
            log_record = {
                "ts": _utcnow(),
                "level": "info" if status_code and status_code < 400 else "error",
                "request_id": request_id,
                "method": request.method,
                "path": path,
                "status": status_code,
                "latency_ms": round(latency_ms, 2),
            }
            # Merge in webhook context if present
            context = getattr(request.state, "log_context", None)
            if context and isinstance(context, dict):
                log_record.update(context)
            # Emit log
            try:
                # Use logger.info with explicit message to ensure
                # python-json-logger serialises the dict as JSON.
                logger.info("request", extra=log_record)
            except Exception:
                # Fall back to printing raw JSON if logging fails
                import json, sys

                sys.stdout.write(json.dumps(log_record) + "\n")
        return response