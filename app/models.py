"""Database initialisation and connection management.

We use the built‑in sqlite3 module exclusively to satisfy the
no‑third‑party‑database constraint of the assignment.  Connections
returned from ``get_connection`` have ``check_same_thread`` disabled
allowing them to be shared across threads, which is safe because all
queries are executed inside async thread pools.  The ``init_db``
function creates the messages table if it does not exist.
"""

from __future__ import annotations

import sqlite3
from contextlib import contextmanager
from typing import Iterator

from .config import settings, logger


def get_connection() -> sqlite3.Connection:
    """Return a new SQLite connection.

    The database path is derived from the ``DATABASE_URL`` environment
    variable via :func:`Settings.db_path<lyftr_backend.app.config.Settings.db_path>`.
    ``check_same_thread`` is disabled to permit usage across threads.
    ``row_factory`` is set to ``sqlite3.Row`` so results can be
    converted into dictionaries easily.
    """
    conn = sqlite3.connect(settings.db_path, check_same_thread=False)
    conn.row_factory = sqlite3.Row
    return conn


def init_db() -> None:
    """Initialise the messages table if it does not already exist.

    This function is synchronous and intended to be run within a
    threadpool via ``starlette.concurrency.run_in_threadpool``.  It
    creates the ``messages`` table with a primary key on
    ``message_id`` and ensures a simple schema suitable for the
    assignment.  The ``created_at`` column captures the server time
    and is populated in application code.
    """
    conn = get_connection()
    try:
        conn.execute(
            """
            CREATE TABLE IF NOT EXISTS messages (
                message_id TEXT PRIMARY KEY,
                from_msisdn TEXT NOT NULL,
                to_msisdn   TEXT NOT NULL,
                ts          TEXT NOT NULL,
                text        TEXT,
                created_at  TEXT NOT NULL
            );
            """
        )
        conn.commit()
    finally:
        conn.close()