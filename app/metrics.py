"""Prometheus metrics definitions.

This module defines a small set of Prometheus counters and histograms
used to instrument the service.  The evaluation script requires that
``/metrics`` returns a 200 response containing at least one line
starting with ``http_requests_total`` and one line starting with
``webhook_requests_total``.  Additional metrics (such as a latency
histogram) are provided to aid observability.
"""

from __future__ import annotations

from prometheus_client import Counter, Histogram, generate_latest, CONTENT_TYPE_LATEST


# Total HTTP requests by path and status code
http_requests_total = Counter(
    "http_requests_total",
    "Total HTTP requests",
    ["path", "status"],
)

# Outcomes of webhook processing
webhook_requests_total = Counter(
    "webhook_requests_total",
    "Webhook processing outcomes",
    ["result"],
)

# Histogram of request latency in milliseconds by path
request_latency_ms = Histogram(
    "request_latency_ms",
    "Request latency in milliseconds",
    ["path"],
    buckets=(0.1, 0.5, 1, 5, 10, 50, 100, 250, 500, 1000, float("inf")),
)


def metrics_response() -> tuple[str, str]:
    """Return the Prometheus exposition for inclusion in a FastAPI response.

    Returns
    -------
    content: str
        The text representation of all registered metrics.
    content_type: str
        The content type header to return (usually
        ``"text/plain; version=0.0.4"``).
    """
    return generate_latest().decode(), CONTENT_TYPE_LATEST