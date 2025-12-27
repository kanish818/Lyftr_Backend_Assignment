"""Database CRUD operations for messages.

To avoid blocking the asyncio event loop, all database work in this
module is performed synchronously within functions that are run in a
threadpool from the FastAPI endpoints.  The functions themselves
expose asynchronous wrappers that delegate to these synchronous
implementations via ``run_in_threadpool``.
"""

from __future__ import annotations

import sqlite3
from datetime import datetime
from typing import Any, Dict, List, Optional, Tuple

from starlette.concurrency import run_in_threadpool

from .models import get_connection


class DuplicateMessageError(Exception):
    """Raised when a message with the same ID already exists."""


def _insert_message_sync(
    message_id: str,
    from_msisdn: str,
    to_msisdn: str,
    ts: str,
    text: Optional[str],
    created_at: str,
) -> None:
    """Synchronously insert a message into the database.

    Raises
    ------
    DuplicateMessageError
        If the ``message_id`` already exists.
    """
    conn = get_connection()
    try:
        conn.execute(
            "INSERT INTO messages (message_id, from_msisdn, to_msisdn, ts, text, created_at) VALUES (?,?,?,?,?,?)",
            (message_id, from_msisdn, to_msisdn, ts, text, created_at),
        )
        conn.commit()
    except sqlite3.IntegrityError as exc:
        raise DuplicateMessageError from exc
    finally:
        conn.close()


async def insert_message(
    message_id: str,
    from_msisdn: str,
    to_msisdn: str,
    ts: str,
    text: Optional[str],
    created_at: str,
) -> None:
    """Asynchronously insert a message.

    This function offloads the synchronous insertion to a threadpool to
    prevent blocking the event loop.  If a duplicate message ID is
    encountered the ``DuplicateMessageError`` will propagate to the
    caller.
    """
    return await run_in_threadpool(
        _insert_message_sync,
        message_id,
        from_msisdn,
        to_msisdn,
        ts,
        text,
        created_at,
    )


def _fetch_messages_sync(
    limit: int,
    offset: int,
    from_filter: Optional[str],
    since: Optional[str],
    q: Optional[str],
) -> Tuple[List[Dict[str, Any]], int]:
    """Synchronously fetch messages with pagination and filters.

    Returns a tuple of the list of messages and the total count for the
    given filters (ignoring limit/offset).  Rows are ordered by
    timestamp ascending then by message_id ascending to satisfy the
    deterministic ordering requirement.
    """
    conn = get_connection()
    try:
        where_clauses: List[str] = []
        params: List[Any] = []
        if from_filter:
            where_clauses.append("from_msisdn = ?")
            params.append(from_filter)
        if since:
            where_clauses.append("ts >= ?")
            params.append(since)
        if q:
            where_clauses.append("LOWER(text) LIKE ?")
            params.append(f"%{q.lower()}%")
        where_sql = ""
        if where_clauses:
            where_sql = "WHERE " + " AND ".join(where_clauses)
        # Total count for the filter
        total = conn.execute(
            f"SELECT COUNT(*) FROM messages {where_sql}",
            tuple(params),
        ).fetchone()[0]
        # Fetch paginated rows
        rows = conn.execute(
            f"SELECT message_id, from_msisdn, to_msisdn, ts, text FROM messages {where_sql} ORDER BY ts ASC, message_id ASC LIMIT ? OFFSET ?",
            tuple(params + [limit, offset]),
        ).fetchall()
        data = []
        for row in rows:
            data.append(
                {
                    "message_id": row["message_id"],
                    "from": row["from_msisdn"],
                    "to": row["to_msisdn"],
                    "ts": row["ts"],
                    "text": row["text"],
                }
            )
        return data, total
    finally:
        conn.close()


async def fetch_messages(
    limit: int,
    offset: int,
    from_filter: Optional[str],
    since: Optional[str],
    q: Optional[str],
) -> Tuple[List[Dict[str, Any]], int]:
    """Asynchronously fetch messages with pagination and filters."""
    return await run_in_threadpool(
        _fetch_messages_sync, limit, offset, from_filter, since, q
    )


def _compute_stats_sync() -> Dict[str, Any]:
    """Synchronously compute analytics for the /stats endpoint."""
    conn = get_connection()
    try:
        total_messages = conn.execute("SELECT COUNT(*) FROM messages").fetchone()[0]
        senders_count = conn.execute("SELECT COUNT(DISTINCT from_msisdn) FROM messages").fetchone()[0]
        # Top 10 senders by message count
        per_sender = conn.execute(
            """
            SELECT from_msisdn AS sender, COUNT(*) AS count
            FROM messages
            GROUP BY from_msisdn
            ORDER BY count DESC, sender ASC
            LIMIT 10
            """
        ).fetchall()
        messages_per_sender = [
            {"from": row["sender"], "count": row["count"]} for row in per_sender
        ]
        # first and last message timestamps
        first_ts = conn.execute("SELECT MIN(ts) FROM messages").fetchone()[0]
        last_ts = conn.execute("SELECT MAX(ts) FROM messages").fetchone()[0]
        return {
            "total_messages": total_messages,
            "senders_count": senders_count,
            "messages_per_sender": messages_per_sender,
            "first_message_ts": first_ts,
            "last_message_ts": last_ts,
        }
    finally:
        conn.close()


async def compute_stats() -> Dict[str, Any]:
    """Asynchronously compute analytics for the /stats endpoint."""
    return await run_in_threadpool(_compute_stats_sync)