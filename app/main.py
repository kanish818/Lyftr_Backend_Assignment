"""FastAPI application for the Lyftr backend assignment.

This module wires together configuration, storage, metrics and logging to
expose the required HTTP endpoints.  The service can be run with
``uvicorn lyftr_backend.app.main:app``.  When containerised via the
provided Dockerfile and docker‑compose configuration the service
listens on port 8000.
"""

from __future__ import annotations

import json
import hmac
import hashlib
from datetime import datetime, timezone
from typing import Optional

from fastapi import Depends, FastAPI, HTTPException, Query, Request, Response, status
from fastapi.exceptions import RequestValidationError
from pydantic import ValidationError
from starlette.concurrency import run_in_threadpool

from .config import settings, logger
from .models import init_db, get_connection
from .schemas import WebhookMessage
from .storage import (
    DuplicateMessageError,
    insert_message,
    fetch_messages,
    compute_stats,
)
from .metrics import (
    webhook_requests_total,
    metrics_response,
)
from .logging_utils import LoggingMiddleware


app = FastAPI(title="Lyftr Backend Assignment")

# Attach the logging middleware
app.add_middleware(LoggingMiddleware)

def _safe_extract_message_id(raw_body: bytes) -> Optional[str]:
    try:
        payload = json.loads(raw_body.decode())
    except Exception:
        return None
    message_id = payload.get("message_id")
    if isinstance(message_id, str) and message_id.strip():
        return message_id
    return None


@app.on_event("startup")
async def on_startup() -> None:
    """Initialise the database on application start.

    Database initialisation happens in a background thread so as not to
    block the event loop.  If initialisation fails the error is logged
    and the readiness probe will continue to return 503 until the issue
    is resolved.  The application does not hard fail on startup since
    it should be resilient to transient DB failures.
    """
    try:
        await run_in_threadpool(init_db)
        logger.info("Database initialised", extra={"ts": datetime.now(timezone.utc).isoformat()})
    except Exception as exc:
        logger.error(
            "Database initialisation failed",
            extra={"ts": datetime.now(timezone.utc).isoformat(), "error": str(exc)},
        )


@app.get("/health/live")
async def health_live() -> dict[str, str]:
    """Liveness probe.

    Always returns HTTP 200 once the application has started.  No
    connectivity checks are performed.
    """
    return {"status": "ok"}


@app.get("/health/ready")
async def health_ready() -> dict[str, str]:
    """Readiness probe.

    Returns 200 only if the database is reachable and the webhook
    secret has been provided.  Otherwise returns 503.
    """
    # Secret must be set
    if not settings.webhook_secret:
        raise HTTPException(status_code=status.HTTP_503_SERVICE_UNAVAILABLE)
    # Check DB connectivity and schema
    try:
        conn = get_connection()
        # Try simple query; will fail if table missing
        conn.execute("SELECT 1 FROM messages LIMIT 1")
        conn.close()
        return {"status": "ok"}
    except Exception:
        raise HTTPException(status_code=status.HTTP_503_SERVICE_UNAVAILABLE)


@app.post("/webhook", status_code=200)
async def webhook_endpoint(request: Request) -> dict[str, str]:
    """Ingest inbound webhook messages exactly once.

    This endpoint verifies the HMAC signature, validates the payload
    against the :class:`WebhookMessage` schema and inserts it into the
    database.  Duplicate message IDs are ignored but still return a
    200 response.  On signature failure a 401 is returned and no
    database changes occur.  On validation errors a 422 is returned.
    """
    # Ensure secret is configured; if not treat as service unavailable
    if not settings.webhook_secret:
        raise HTTPException(status_code=status.HTTP_503_SERVICE_UNAVAILABLE)
    raw_body: bytes = await request.body()
    # Compute expected HMAC signature
    digest = hmac.new(
        settings.webhook_secret.encode("utf-8"),
        raw_body,
        hashlib.sha256,
    ).hexdigest()
    provided_sig = request.headers.get("X-Signature")
    if not provided_sig or not hmac.compare_digest(digest, provided_sig):
        # Log context for invalid signature
        message_id = _safe_extract_message_id(raw_body)
        request.state.log_context = {
            "result": "invalid_signature",
            "dup": False,
            **({"message_id": message_id} if message_id else {}),
        }
        webhook_requests_total.labels(result="invalid_signature").inc()
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="invalid signature",
        )
    # Parse JSON body
    try:
        body_dict = json.loads(raw_body.decode())
    except json.JSONDecodeError:
        request.state.log_context = {
            "result": "validation_error",
            "dup": False,
        }
        webhook_requests_total.labels(result="validation_error").inc()
        raise RequestValidationError(
            [
                {
                    "loc": ["body"],
                    "msg": "Invalid JSON",
                    "type": "value_error.jsondecode",
                }
            ]
        )
    # Validate payload via Pydantic
    try:
        payload = WebhookMessage.model_validate(body_dict)
    except ValidationError as exc:
        # Pydantic will produce a validation error; return 422
        message_id = body_dict.get("message_id") if isinstance(body_dict, dict) else None
        request.state.log_context = {
            "result": "validation_error",
            "dup": False,
            **({"message_id": message_id} if isinstance(message_id, str) and message_id else {}),
        }
        webhook_requests_total.labels(result="validation_error").inc()
        raise RequestValidationError(exc.errors())
    # Insert into DB
    server_ts = datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
    duplicate = False
    try:
        await insert_message(
            payload.message_id,
            payload.from_,
            payload.to,
            payload.ts,
            payload.text,
            server_ts,
        )
        result = "created"
    except DuplicateMessageError:
        duplicate = True
        result = "duplicate"
    # Update metrics
    webhook_requests_total.labels(result=result).inc()
    # Populate logging context for this request
    request.state.log_context = {
        "message_id": payload.message_id,
        "dup": duplicate,
        "result": result,
    }
    return {"status": "ok"}


@app.get("/messages")
async def list_messages(
    *,
    limit: int = Query(50, ge=1, le=100),
    offset: int = Query(0, ge=0),
    from_filter: Optional[str] = Query(None, alias="from"),
    since: Optional[str] = Query(None),
    q: Optional[str] = Query(None),
) -> dict[str, object]:
    """List stored messages with pagination and filters.

    The ``from`` query parameter filters by exact sender match; ``since``
    filters by messages with ``ts`` >= the provided timestamp; and
    ``q`` performs a case‑insensitive substring search over the text
    body.  Results are deterministically ordered by timestamp then
    message ID.  The total count returned reflects all records
    matching the filter criteria regardless of limit and offset.
    """
    # Validate since timestamp if provided
    if since:
        try:
            datetime.strptime(since, "%Y-%m-%dT%H:%M:%SZ")
        except Exception:
            raise HTTPException(
                status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
                detail="since must be an ISO-8601 UTC string with a Z suffix",
            )
    messages, total = await fetch_messages(limit, offset, from_filter, since, q)
    return {
        "data": messages,
        "total": total,
        "limit": limit,
        "offset": offset,
    }


@app.get("/stats")
async def stats_endpoint() -> dict[str, object]:
    """Return simple analytics about stored messages."""
    return await compute_stats()


@app.get("/metrics")
async def metrics_endpoint() -> Response:
    """Expose Prometheus metrics for scraping."""
    content, content_type = metrics_response()
    return Response(content=content, media_type=content_type)
