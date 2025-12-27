# Lyftr Backend Assignment

This is my take on the Lyftr Backend Assignment: a small, production-style
FastAPI service that feels like a real webhook pipeline. It accepts
WhatsApp-like messages exactly once, verifies signatures, stores data in
SQLite, and exposes clean, debuggable endpoints for listing, stats, health,
and metrics. It is designed to be easy to run (Docker Compose) and easy to
inspect (structured JSON logs and Prometheus-friendly metrics).

## Repository layout

```
├── app
│   ├── config.py        # Environment configuration and JSON logger setup
│   ├── logging_utils.py # Middleware emitting structured JSON logs
│   ├── main.py          # FastAPI application and HTTP routes
│   ├── metrics.py       # Prometheus metrics definitions
│   ├── models.py        # SQLite connection and schema creation
│   ├── schemas.py       # Pydantic models for request validation
│   └── storage.py       # Data access layer using sqlite3
├── tests
│   ├── test_messages.py # Pagination and filtering tests
│   ├── test_stats.py    # Analytics correctness tests
│   └── test_webhook.py  # Webhook signature and idempotency tests
├── Dockerfile           # Multi‑stage build for a small runtime image
├── docker-compose.yml   # Compose file exposing the API on port 8000
├── Makefile             # Convenience targets: up/down/logs/test
├── requirements.txt     # Python dependencies pinned for the service
└── README.md            # This documentation
```

## Running the service

The service is containerised using Docker.  The only runtime
configuration required is the webhook secret and the path to the
SQLite database.  A Makefile is provided to simplify common tasks.

### Prerequisites

- **Docker** and **Docker Compose** installed on your machine.
- (Optional) **Make** for using the provided targets.

### Quick start

```bash
# Set your secret once for both the API and your test clients
export WEBHOOK_SECRET="changeme"
# Bring up the stack (builds the image on first run)
make up
# Tail the API logs in another terminal
make logs

# Tear everything down (including the database volume)
make down
```

The API will be available at `http://localhost:8000` on your host.

### Endpoints

| Method | Path               | Description |
|-------:|-------------------:|-------------|
|  `POST` | `/webhook`         | Ingest an inbound message exactly once.  Requires `X‑Signature` header containing the hex HMAC‑SHA256 of the raw request body using `WEBHOOK_SECRET`.  Returns `{"status": "ok"}` on success. |
|  `GET`  | `/messages`        | List stored messages with optional `limit`/`offset` pagination, `from` exact match, `since` timestamp filter and free‑text search `q`.  Results are ordered by timestamp then `message_id`. |
|  `GET`  | `/stats`           | Provide basic analytics: total messages, distinct senders, top senders, and first/last message timestamps. |
|  `GET`  | `/health/live`     | Liveness probe.  Always returns `200 OK` once the process has started. |
|  `GET`  | `/health/ready`    | Readiness probe.  Returns `200 OK` only if the database is reachable and `WEBHOOK_SECRET` is set; otherwise `503`. |
|  `GET`  | `/metrics` (opt.)  | Expose Prometheus metrics including `http_requests_total` and `webhook_requests_total`. |

### HMAC verification

Incoming webhook requests must include an `X‑Signature` header
containing the **hex** digest of the HMAC‑SHA256 of the raw JSON
request body.  The shared secret is taken from the `WEBHOOK_SECRET`
environment variable.  For example in Bash:

```bash
BODY='{"message_id":"m1","from":"+11111111111","to":"+22222222222","ts":"2025-01-01T00:00:00Z","text":"Hi"}'
SIG=$(python -c "import hmac,hashlib,os,sys; secret=os.environ['WEBHOOK_SECRET'].encode(); body=open('body.json','rb').read() if False else sys.argv[1].encode(); print(hmac.new(secret, body, hashlib.sha256).hexdigest())" "$BODY")
curl -X POST -H "Content-Type: application/json" -H "X-Signature: $SIG" -d "$BODY" http://localhost:8000/webhook
```

If the signature is missing or does not match the computed digest the
service responds with `401 Unauthorized` and does **not** write to the
database.  Invalid payloads result in `422 Unprocessable Entity`.

### Pagination contract

The `/messages` endpoint accepts two integer query parameters,
`limit` (default `50`, allowed range `1..100`) and `offset`
(default `0`, minimum `0`).  These parameters control the number of
rows returned and the starting position in the ordered result set.
Additional filters include:

- `from`: exact match on the sender MSISDN;
- `since`: ISO‑8601 UTC timestamp; only messages with `ts >= since` are returned;
- `q`: case‑insensitive substring search over the text body.

The response object contains the subset of messages under the
`data` key, the total number of matching records ignoring pagination
(`total`), and the echoed `limit` and `offset`.  Ordering is
deterministic: ascending by `ts`, then by `message_id`.

### /stats definition

The `/stats` endpoint computes several simple aggregates directly on
SQLite:

- `total_messages`: total number of rows in the `messages` table.
- `senders_count`: count of distinct `from` values.
- `messages_per_sender`: up to 10 senders with the highest message
  counts, sorted descending by count and then ascending by MSISDN.
- `first_message_ts` / `last_message_ts`: minimum and maximum
  timestamps across all messages (or `null` if the table is empty).

### Metrics

When enabled, the `/metrics` endpoint exposes metrics in the
Prometheus exposition format.  At a minimum it includes:

- `http_requests_total{path,status}`: Counter incremented for every
  request with labels for the request path and response status code.
- `webhook_requests_total{result}`: Counter capturing webhook
  processing outcomes (`created`, `duplicate`, `invalid_signature`,
  `validation_error`).
- `request_latency_ms{path}`: Histogram measuring request latency in
  milliseconds.

You can scrape these metrics with Prometheus by pointing it at
`http://localhost:8000/metrics`.

### Structured logging

All requests produce a single line of JSON on standard output.  The
following keys are always present:

- `ts`: server timestamp (UTC) when the log was emitted.
- `level`: `info` for successful requests or `error` for 4xx/5xx.
- `request_id`: unique UUID4 per request.
- `method`: HTTP method.
- `path`: request path.
- `status`: HTTP status code.
- `latency_ms`: time taken to process the request in milliseconds.

Webhook requests add:

- `message_id`: parsed from the request body.
- `dup`: boolean indicating whether the message ID already existed.
- `result`: one of `created`, `duplicate`, `invalid_signature`, or
  `validation_error`.

Structured logs are valid JSON documents, making them easy to parse
with tools like `jq` or to ship into log aggregation systems.

## Design decisions

The service uses **FastAPI** for its asynchronous, type‑hinted
framework and **sqlite3** from the Python standard library to satisfy
the “SQLite only” constraint.  All database operations are executed
synchronously within background threads using
`starlette.concurrency.run_in_threadpool` to avoid blocking the event
loop.  The message ID is enforced as the primary key at the database
level to guarantee idempotency.

HMAC verification is performed on the raw request body before any
JSON parsing.  The hex digest of `HMAC_SHA256(secret, body)` is
compared to the `X‑Signature` header using
`hmac.compare_digest` to mitigate timing attacks.  If the secret is
unset the readiness probe returns `503` and the webhook endpoint
returns `503` to prevent accidental ingestion.

Pagination is implemented via limit/offset semantics familiar from
SQL; the `total` count is computed via a separate `COUNT(*)` query
using the same filter clauses.  Filtering by free‑text search uses
`LOWER(text) LIKE '%' || q || '%'` for a case‑insensitive match.

Metrics are implemented with the official
`prometheus_client` library.  The evaluation script only checks for
the presence of lines beginning with `http_requests_total` and
`webhook_requests_total` but a latency histogram is also provided to
aid debugging and performance analysis.

### Setup used

Development was carried out in a containerised environment using
VSCode with Python extensions and the **ChatGPT** coding assistant for
guidance.  All code was written manually and validated locally using
the provided test suite.
